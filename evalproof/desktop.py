"""Local desktop UI over the EvalProof scan entry point."""

from copy import deepcopy
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

import yaml

from evalproof import __version__
from evalproof.artifact import create_artifact_from_file, detect_file_format
from evalproof.cli import main, write_json_report
from evalproof.config import ConfigError, load_config, parse_and_validate_config_dict
from evalproof.desktop_compare import ComparePanel, load_comparison
from evalproof.desktop_theme import (
    ACCENT, BORDER, FONT, FOCUS, SELECTED, STRIPE, SURFACE, TEXT, apply_theme, insert_row,
)
from evalproof.discovery import discover_files, select_files
from evalproof.rule_engine import default_registry


PROGRESS_PREFIX = "evalproof-progress "
SPLITS = {"train": "training_dataset", "validation": "evaluation_dataset", "test": "evaluation_dataset"}


def scan_arguments(root, files, rule_ids, output, config=None):
    args = ["scan", str(root), "--json", "--output", str(output), "--rules", ",".join(rule_ids)]
    if config is not None:
        args.extend(("--config", str(config)))
    for path in files or ():
        args.append(f"--file={path}")
    return args


def _stream_worker(process, messages, comparison_path=None):
    with process.stdout:
        for line in process.stdout:
            if line.startswith(PROGRESS_PREFIX):
                messages.put(("progress", json.loads(line[len(PROGRESS_PREFIX):])))
            elif line.strip():
                messages.put(("log", line.strip()))
    code = process.wait()
    if code == 0 and comparison_path is not None:
        try:
            messages.put(("comparison", load_comparison(comparison_path)))
        except (OSError, ValueError, KeyError, TypeError):
            messages.put(("log", "Could not read the comparison result."))
            code = 6
    messages.put(("exit", code))


def _worker(arguments):
    def progress(event):
        print(PROGRESS_PREFIX + json.dumps(event, ensure_ascii=True), flush=True)

    return main(arguments, progress=progress)


def _source_config(root, config):
    if config.config_path is None:
        return {}
    with (root / config.config_path).open(encoding="utf-8") as stream:
        return yaml.safe_load(stream) or {}


def _selected_root(paths):
    return Path(os.path.commonpath([str(Path(path).resolve().parent) for path in paths]))


class Desktop:
    def __init__(self, window, tk, ttk, dialogs):
        self.window, self.tk, self.ttk = window, tk, ttk
        self.file_dialog, self.message_box = dialogs
        self.root = None
        self.files = None
        self.source_config = {}
        self.paths = []
        self.overrides = {}
        self.detected_roles = {}
        self.report = None
        self.process = None
        self.job = None
        self.comparison_view = None
        self.scratch = None
        self.cancelled = False
        self.closing = False
        self.messages = SimpleQueue()
        self.rules = default_registry.get_all_rules()
        self.finding_details = {}
        self.folder_text = tk.StringVar(value="No dataset selected")
        self.status = tk.StringVar(value="Ready")
        self.split = tk.StringVar(value="")
        self.fields = tk.StringVar()
        self.message_field = tk.StringVar()
        self.message_roles = tk.StringVar()
        self.rule_description = tk.StringVar()
        window.title("EvalProof")
        window.geometry("1160x740")
        window.minsize(760, 570)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.build()

    def build(self):
        tk, ttk = self.tk, self.ttk
        apply_theme(self.window, ttk)

        scale = max(1, .75 * float(self.window.tk.call("tk", "scaling")))
        rail = ttk.Frame(self.window, width=round(144 * scale), padding=(12, 17), style="Canvas.TFrame")
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        ttk.Separator(self.window, orient="vertical").pack(side="left", fill="y")
        brand = ttk.Frame(rail, style="Canvas.TFrame")
        brand.pack(fill="x", pady=(0, 26))
        tk.Label(brand, text="E", font=(FONT, 10, "bold"), foreground=SURFACE, background=ACCENT,
                 padx=6, pady=2).pack(side="left", padx=(0, 5))
        ttk.Label(brand, text="EvalProof", style="Brand.TLabel").pack(side="left")
        ttk.Label(rail, text=f"v{__version__}", style="RailCaption.TLabel").pack(side="bottom", anchor="w")

        page = ttk.Frame(self.window, padding=(18, 12))
        page.pack(side="left", fill="both", expand=True)
        self.scan_controls = ttk.Frame(page)
        self.scan_controls.pack(fill="x")
        self.scan_heading = tk.StringVar(value="Dataset inputs")
        ttk.Label(self.scan_controls, textvariable=self.scan_heading, style="PageTitle.TLabel").pack(anchor="w")
        toolbar = ttk.Frame(self.scan_controls)
        toolbar.pack(fill="x", pady=(10, 9))
        self.folder_button = ttk.Button(toolbar, text="Choose folder", command=self.choose_folder)
        self.files_button = ttk.Button(toolbar, text="Choose files", command=self.choose_files)
        self.folder_button.pack(side="left", padx=(0, 6))
        self.files_button.pack(side="left")
        self.run_button = ttk.Button(toolbar, text="Run scan", style="Accent.TButton", command=self.start)
        self.run_button.pack(side="right")
        self.folder_entry = ttk.Entry(toolbar, textvariable=self.folder_text, state="readonly")
        self.folder_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self.folder_text.trace_add("write", lambda *_args: self.window.after_idle(self.folder_entry.xview_moveto, 1))
        ttk.Separator(self.scan_controls).pack(fill="x")

        self.tabs = ttk.Notebook(page, style="Workspace.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        inputs = ttk.Frame(self.tabs, padding=(0, 12, 0, 4))
        results = ttk.Frame(self.tabs, padding=(0, 12, 0, 4))
        self.tabs.add(inputs, text="Inputs")
        self.tabs.add(results, text="Results")
        self.results_tab = results
        self.compare_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.compare_tab, text="Compare")
        self.compare = ComparePanel(self, self.compare_tab)
        self.nav_buttons = {}
        for label, items in (
            ("DATASETS", (("Inputs", inputs), ("Results", results))),
            ("REPORTS", (("Compare", self.compare_tab),)),
        ):
            ttk.Label(rail, text=label, style="RailCaption.TLabel", padding=(8, 0)).pack(anchor="w", pady=(0, 5))
            for title, tab in items:
                active = tab == inputs
                button = ttk.Button(rail, text=title, style="Current.Nav.TButton" if active else "Nav.TButton",
                                    command=lambda target=tab: self.tabs.select(target))
                button.pack(fill="x", pady=(0, 2))
                self.nav_buttons[str(tab)] = button
            ttk.Frame(rail, style="Canvas.TFrame", height=14).pack(fill="x")
        self.tabs.bind("<<NotebookTabChanged>>", self.change_tab)
        self.tabs.enable_traversal()

        inputs.columnconfigure(0, weight=3, uniform="inputs")
        inputs.columnconfigure(1, weight=2, uniform="inputs")
        inputs.rowconfigure(0, weight=1)
        datasets = ttk.Frame(inputs, padding=(0, 0, 10, 0))
        datasets.grid(row=0, column=0, sticky="nsew")
        rules = ttk.Frame(inputs)
        rules.grid(row=0, column=1, sticky="nsew")

        ttk.Label(datasets, text="Datasets", style="Section.TLabel").pack(anchor="w")
        self.input_table = self.table(datasets, ("File", "Split / role", "Model input"), (145, 82, 88), height=4,
                                      stretch=("File",))
        self.input_table.bind("<<TreeviewSelect>>", self.show_mapping)
        editor = ttk.Frame(datasets)
        editor.pack(before=self.input_table.master, side="bottom", fill="x", pady=(5, 0))
        editor.columnconfigure(1, weight=1)
        ttk.Label(editor, text="Input mapping", style="Muted.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(1, 4),
        )
        for row, (name, variable) in enumerate((
            ("Split", self.split), ("Text fields", self.fields),
            ("Message field", self.message_field), ("Message roles", self.message_roles),
        ), 1):
            ttk.Label(editor, text=name).grid(row=row, column=0, sticky="w", padx=(0, 6), pady=1)
            if row == 1:
                control = ttk.Combobox(editor, textvariable=variable, values=("", *SPLITS), state="readonly")
            else:
                control = ttk.Entry(editor, textvariable=variable)
            control.grid(row=row, column=1, sticky="ew", pady=1)
        self.mapping_button = ttk.Button(editor, text="Apply mapping", command=self.apply_mapping)
        self.mapping_button.grid(row=5, column=1, sticky="e", pady=(5, 0))

        rule_header = ttk.Frame(rules)
        rule_header.pack(fill="x")
        ttk.Label(rule_header, text="Rules", style="Section.TLabel").pack(side="left")
        ttk.Button(rule_header, text="Select all", command=self.select_all_rules).pack(side="right")
        rule_frame = ttk.Frame(rules)
        rule_frame.pack(fill="both", expand=True, pady=(4, 6))
        self.rule_list = tk.Listbox(
            rule_frame, selectmode="extended", exportselection=False, borderwidth=0,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=FOCUS,
            background=SURFACE, foreground=TEXT, selectbackground=SELECTED, selectforeground=TEXT,
            font=(FONT, 10), activestyle="dotbox",
        )
        scroll = ttk.Scrollbar(rule_frame, command=self.rule_list.yview)
        horizontal = ttk.Scrollbar(rule_frame, orient="horizontal", command=self.rule_list.xview)
        self.rule_list.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        scroll.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        self.rule_list.pack(fill="both", expand=True)
        for rule in self.rules:
            self.rule_list.insert("end", rule.id.split(".", 1)[-1].replace("_", " "))
        self.select_all_rules()
        self.rule_list.bind("<<ListboxSelect>>", self.describe_rule)
        description = ttk.Label(rules, textvariable=self.rule_description, wraplength=280, anchor="nw",
                                style="Muted.TLabel", padding=(0, 5))
        description.pack(before=rule_frame, side="bottom", fill="x")
        rules.bind("<Configure>", lambda event: description.configure(wraplength=max(160, event.width - 8)))

        result_header = ttk.Frame(results)
        result_header.pack(fill="x", pady=(0, 6))
        self.result_summary = tk.StringVar(value="No scan results")
        ttk.Label(result_header, textvariable=self.result_summary, style="Muted.TLabel").pack(side="left")
        self.export_button = ttk.Button(result_header, text="Export JSON", command=self.export, state="disabled")
        self.export_button.pack(side="right")
        summary = ttk.Frame(results, style="Inset.TFrame", padding=(11, 7))
        summary.pack(fill="x", pady=(0, 9))
        self.scan_counts = []
        for index, (name, width) in enumerate((("Findings", 3), ("Diagnostics", 3), ("Incomplete", 13))):
            value = tk.StringVar(value="-")
            ttk.Label(summary, text=name, style="Inset.TLabel").grid(row=0, column=2 * index, sticky="w")
            ttk.Label(summary, textvariable=value, style="InspectHeading.TLabel", width=width).grid(
                row=0, column=2 * index + 1, sticky="w", padx=(6, 15),
            )
            self.scan_counts.append(value)
        result_tables = ttk.Frame(results)
        result_tables.pack(fill="both", expand=True)
        result_tables.columnconfigure(0, weight=1)
        comparisons, findings = ttk.Frame(result_tables), ttk.Frame(result_tables)
        for i, frame in enumerate((comparisons, findings)):
            result_tables.rowconfigure(i, weight=1, uniform="results")
            frame.grid(row=i, column=0, sticky="nsew")
        ttk.Label(comparisons, text="Coverage", style="Muted.TLabel").pack(anchor="w")
        self.pair_table = self.table(
            comparisons, ("Comparison", "Split pair", "Affected / comparable / total", "Coverage"),
            (150, 113, 167, 108), height=3, numeric=("Affected / comparable / total",),
        )
        ttk.Label(findings, text="Findings and diagnostics", style="Muted.TLabel").pack(anchor="w")
        self.finding_table = self.table(findings, ("Rule or diagnostic", "Severity", "Location"),
                                        (270, 80, 240), height=3)
        self.finding_table.bind("<<TreeviewSelect>>", self.show_finding)
        self.finding_text = tk.StringVar()
        details = ttk.Label(results, textvariable=self.finding_text, anchor="nw", wraplength=680,
                            style="Muted.TLabel", padding=(0, 3))
        details.pack(before=result_tables, side="bottom", fill="x", pady=(6, 0))
        results.bind("<Configure>", lambda event: details.configure(wraplength=max(280, event.width - 24)))

        footer = ttk.Frame(page)
        footer.pack(before=self.tabs, side="bottom", fill="x", pady=(5, 0))
        ttk.Separator(footer).pack(fill="x", pady=(0, 6))
        row = ttk.Frame(footer)
        row.pack(fill="x")
        ttk.Label(row, textvariable=self.status, style="Muted.TLabel", padding=(0, 5)).pack(side="left")
        self.progress = ttk.Progressbar(row, mode="determinate", length=135)
        self.cancel_button = ttk.Button(row, text="Cancel", command=self.cancel, state="disabled")
        self.run_button.configure(state="disabled")

    def change_tab(self, _event=None):
        selected = self.tabs.select()
        for tab, button in self.nav_buttons.items():
            button.configure(style="Current.Nav.TButton" if tab == selected else "Nav.TButton")
        if selected == str(self.compare_tab):
            self.scan_controls.pack_forget()
        else:
            self.scan_heading.set("Scan results" if selected == str(self.results_tab) else "Dataset inputs")
            if not self.scan_controls.winfo_manager():
                self.scan_controls.pack(before=self.tabs, fill="x")

    def table(self, parent, columns, widths, height, *, numeric=(), stretch=None):
        ttk = self.ttk
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=(4, 2))
        table = ttk.Treeview(frame, columns=columns, show="headings", height=height, selectmode="browse")
        table.tag_configure("stripe", background=STRIPE)
        scale = max(1, .75 * float(self.window.tk.call("tk", "scaling")))
        for name, width in zip(columns, widths):
            anchor = "e" if name in numeric else "w"
            table.heading(name, text=name, anchor=anchor)
            table.column(name, width=round(width * scale), minwidth=round(45 * scale),
                         anchor=anchor, stretch=stretch is None or name in stretch)
        scroll = ttk.Scrollbar(frame, command=table.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        scroll.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        table.pack(fill="both", expand=True)
        return table

    def select_all_rules(self):
        self.rule_list.selection_set(0, "end")
        self.describe_rule()

    def describe_rule(self, _event=None):
        selection = self.rule_list.curselection()
        if not selection:
            self.rule_description.set("")
            return
        rule = self.rules[self.rule_list.index("active")]
        self.rule_description.set(rule.description)

    def choose_folder(self):
        chosen = self.file_dialog.askdirectory(parent=self.window, title="Choose dataset folder", mustexist=True)
        if chosen:
            self.open_inputs(Path(chosen))

    def choose_files(self):
        chosen = self.file_dialog.askopenfilenames(
            parent=self.window, title="Choose dataset files",
            filetypes=[("Dataset files", "*.json *.jsonl *.ndjson *.csv *.yaml *.yml *.toml *.parquet *.txt *.md"),
                       ("All files", "*")],
        )
        if chosen:
            try:
                self.open_inputs(_selected_root(chosen), list(chosen))
            except ValueError as error:
                self.message_box.showerror("Cannot select these files", str(error), parent=self.window)

    def open_inputs(self, root, files=None):
        try:
            root = root.resolve()
            resolved_files = None if files is None else select_files(str(root), files)
            config = load_config(str(root))
            document = _source_config(root, config)
            paths = discover_files(str(root), config) if resolved_files is None else resolved_files
            paths = [path for path in paths if detect_file_format(path) is not None]
        except (ConfigError, OSError, ValueError) as error:
            self.message_box.showerror("Cannot open dataset", str(error), parent=self.window)
            return
        self.root, self.files, self.paths = root, resolved_files, paths
        self.source_config = document
        self.overrides = {
            item.path: deepcopy(raw)
            for item, raw in zip(config.artifacts, document.get("artifacts", ()))
            if resolved_files is None or item.path in resolved_files
        }
        for path, override in self.overrides.items():
            override["path"] = path
        self.detected_roles = {
            path: sorted(create_artifact_from_file(str(root), path, config).roles) for path in paths
        }
        self.folder_text.set(str(root))
        self.clear_results()
        self.refresh_inputs()
        self.status.set(f"{len(paths)} files selected")
        self.tabs.select(0)
        self.rule_list.selection_clear(0, "end")
        for i, rule in enumerate(self.rules):
            if rule.id not in config.disabled_rules:
                self.rule_list.selection_set(i)
        self.describe_rule()
        self.run_button.configure(state="normal" if paths else "disabled")

    def refresh_inputs(self, selected=None):
        self.input_table.delete(*self.input_table.get_children())
        for index, path in enumerate(self.paths):
            override = self.overrides.get(path, {})
            settings = override.get("model_input", {})
            fields = list(settings.get("fields", ()))
            if "messages" in settings:
                fields.append(settings["messages"]["field"] + " (" + ", ".join(settings["messages"]["roles"]) + ")")
            inferred = [role.removesuffix("_dataset").replace("_", " ") for role in self.detected_roles[path]]
            split = override.get("split") or ", ".join(inferred)
            insert_row(self.input_table, index, (path, split, ", ".join(fields)), iid=path)
        target = selected or next(iter(self.paths), None)
        if target:
            self.input_table.selection_set(target)
            self.input_table.focus(target)
        self.show_mapping()

    def show_mapping(self, _event=None):
        selected = self.input_table.selection()
        item = self.overrides.get(selected[0], {}) if selected else {}
        self.split.set(item.get("split", ""))
        settings = item.get("model_input", {})
        self.fields.set(", ".join(settings.get("fields", ())))
        messages = settings.get("messages", {})
        self.message_field.set(messages.get("field", ""))
        self.message_roles.set(", ".join(messages.get("roles", ())))
        self.mapping_button.configure(state="normal" if selected and self.process is None else "disabled")

    def apply_mapping(self):
        selected = self.input_table.selection()
        if not selected:
            return
        path = selected[0]
        override = deepcopy(self.overrides.get(path, {"path": path, "roles": self.detected_roles[path]}))
        new_split = self.split.get()
        fields = [field.strip() for field in self.fields.get().split(",") if field.strip()]
        roles = [role.strip() for role in self.message_roles.get().split(",") if role.strip()]
        message_field = self.message_field.get().strip()
        override.pop("model_input", None)
        if new_split:
            override["split"] = new_split
            if override["roles"] != ["benchmark_dataset"] or new_split == "train":
                override["roles"] = [SPLITS[new_split]]
        else:
            override.pop("split", None)
        settings = {}
        if fields:
            settings["fields"] = fields
        if message_field or roles:
            settings["messages"] = {"field": message_field, "roles": roles}
        if settings:
            override["model_input"] = settings
        try:
            parse_and_validate_config_dict({"artifacts": [override]})
        except ConfigError as error:
            self.message_box.showerror("Invalid dataset mapping", str(error), parent=self.window)
            return
        self.overrides[path] = override
        self.refresh_inputs(path)

    def start(self):
        if self.root is None or self.process is not None or not self.paths:
            return
        rules = [self.rules[i].id for i in self.rule_list.curselection()]
        if not rules:
            self.status.set("Select at least one rule")
            return
        config = {**self.source_config, "artifacts": list(self.overrides.values())}
        try:
            parse_and_validate_config_dict(config)
        except ConfigError as error:
            self.message_box.showerror("Invalid scan configuration", str(error), parent=self.window)
            return
        self.clear_results()
        try:
            folder = self.prepare_job("scan")
            config_path = folder / "config.yaml"
            config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
            self.start_worker(scan_arguments(self.root, self.files, rules, self.report_path, config_path))
        except OSError as error:
            self.finish(None, str(error))

    def start_compare(self):
        if self.process is not None or not all(self.compare.paths):
            return
        self.compare.clear("Comparing reports...")
        try:
            self.prepare_job("comparison")
            self.start_worker(["compare", *(str(path) for path in self.compare.paths),
                               "--json", "--output", str(self.report_path)])
        except OSError as error:
            self.finish(None, str(error))

    def prepare_job(self, kind):
        self.job = kind
        self.cancelled = False
        self.comparison_view = None
        self.messages = SimpleQueue()
        self.last_log = ""
        self.scratch = TemporaryDirectory(prefix="evalproof-desktop-")
        folder = Path(self.scratch.name)
        self.report_path = folder / "report.json"
        return folder

    def start_worker(self, args):
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-m", "evalproof.desktop", "--worker", *args],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        is_comparison = self.job == "comparison"
        path = self.report_path if is_comparison else None
        Thread(target=_stream_worker, args=(self.process, self.messages, path), daemon=True).start()
        self.set_busy(True)
        self.status.set("Comparing reports" if is_comparison else "Starting scan")
        if is_comparison:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        self.window.after(75, self.poll)

    def set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for button in (self.folder_button, self.files_button):
            button.configure(state=state)
        self.run_button.configure(state="normal" if not busy and self.paths else "disabled")
        self.mapping_button.configure(state="normal" if not busy and self.input_table.selection() else "disabled")
        self.compare.set_busy(busy)
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if busy:
            self.progress.pack(side="right", padx=(10, 0))
            self.cancel_button.pack(side="right")
        else:
            self.progress.pack_forget()
            self.cancel_button.pack_forget()

    def poll(self):
        while True:
            try:
                event, value = self.messages.get_nowait()
            except Empty:
                break
            if event == "exit":
                self.finish(value, self.last_log)
                return
            if event == "log":
                self.last_log = value
            elif event == "comparison":
                if not self.cancelled:
                    self.comparison_view = value
            elif not self.cancelled:
                stage = value["stage"]
                if stage == "index":
                    self.progress.configure(maximum=max(1, value["total"]), value=value["completed"])
                    self.status.set(f"Indexing files {value['completed']}/{value['total']}")
                elif stage == "rules":
                    self.status.set("Checking dataset rules")
                else:
                    self.status.set("Writing report")
        self.window.after(75, self.poll)

    def finish(self, code, message):
        self.process = None
        is_comparison = self.job == "comparison"
        self.job = None
        self.set_busy(False)
        if is_comparison:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
            if self.cancelled:
                self.compare.clear("Comparison cancelled")
                self.status.set("Comparison cancelled")
            elif code == 0 and self.comparison_view is not None:
                self.compare.show(self.comparison_view, self.report_path, self.scratch)
                self.scratch = None
                self.status.set("Comparison complete")
            else:
                self.compare.clear("Comparison failed")
                self.status.set("Comparison failed")
                if not self.closing:
                    self.message_box.showerror("Comparison failed", message or "No comparison report was produced.",
                                               parent=self.window)
            self.comparison_view = None
        elif self.cancelled:
            self.status.set("Scan cancelled")
        elif code in (0, 1) and self.report_path.is_file():
            try:
                self.report = json.loads(self.report_path.read_text(encoding="utf-8"))
                self.show_report(code)
            except (OSError, ValueError, KeyError, TypeError):
                self.clear_results()
                self.status.set("Could not read the scan report")
        else:
            self.status.set("Scan failed" if code is None else f"Scan failed (exit {code})")
            if not self.closing:
                self.message_box.showerror("Scan failed", message or "No scan report was produced.", parent=self.window)
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None
        if self.closing:
            self.compare.release()
            self.window.destroy()

    def cancel(self):
        if self.process is not None:
            self.cancelled = True
            self.status.set("Cancelling comparison" if self.job == "comparison" else "Cancelling scan")
            if self.process.poll() is None:
                self.process.terminate()
            self.cancel_button.configure(state="disabled")

    def close(self):
        if self.process is None:
            self.compare.release()
            self.window.destroy()
        else:
            self.closing = True
            self.cancel()

    def clear_results(self):
        self.report = None
        self.finding_details.clear()
        self.result_summary.set("No scan results")
        for value in self.scan_counts:
            value.set("-")
        self.finding_text.set("")
        self.pair_table.delete(*self.pair_table.get_children())
        self.finding_table.delete(*self.finding_table.get_children())
        self.export_button.configure(state="disabled")
        self.progress.configure(value=0)

    def show_report(self, code):
        report = self.report
        coverage = report["scan"].get("rule_coverage", {})
        incomplete = sum(item["status"] in {"partial", "error"} for item in coverage.values())
        unindexed = sum(item["index_status"] != "indexed" for item in report["scan"]["artifacts"])
        findings = report["summary"]["findings_total"]
        self.result_summary.set("Scan summary")
        for value, text in zip(self.scan_counts, (str(findings), str(len(report["diagnostics"])),
                                                  f"{incomplete} rules / {unindexed} files")):
            value.set(text)

        coverage_index = 0
        for rule, item in coverage.items():
            name = rule.split(".", 1)[-1].replace("_", " ")
            pairs = sorted(item.get("pairs", ()), key=lambda pair: pair["status"] == "not_applicable")
            for pair in pairs:
                source, target = pair["splits"]
                population = pair["target"]
                counts = ""
                if pair["status"] != "not_applicable":
                    total = population["total_rows"] if population["total_rows"] is not None else "unknown"
                    counts = f"{pair['affected_target_rows']} / {population['comparable_rows']} / {total}"
                state = pair.get("reason", pair["status"]).replace("_", " ")
                insert_row(self.pair_table, coverage_index, (name, f"{source} -> {target}", counts, state))
                coverage_index += 1
            if "pairs" not in item:
                state = item.get("reason", item["status"]).replace("_", " ")
                training = item.get("training")
                counts = ""
                if training is not None:
                    total = training["total_rows"] if training["total_rows"] is not None else "unknown"
                    counts = f"{item['affected_training_rows']} / {training['comparable_rows']} / {total}"
                insert_row(self.pair_table, coverage_index, (name, "", counts, state))
                coverage_index += 1

        findings = report["findings"][:1000]
        for index, item in enumerate(findings):
            locations = [self.location(loc) for loc in item["locations"]]
            row = insert_row(self.finding_table, index, (item["rule_id"], item["severity"], " | ".join(locations[:2])))
            self.finding_details[row] = f"{item['message']}  {item['recommendation']}"
        for index, item in enumerate(report["diagnostics"][:100], len(findings)):
            row = insert_row(self.finding_table, index, (item["code"], item["severity"], self.location(item)))
            self.finding_details[row] = item["message"]
        self.export_button.configure(state="normal")
        self.progress.configure(value=float(self.progress["maximum"]))
        self.status.set("Complete - CI threshold reached" if code == 1 else "Complete")
        self.tabs.select(self.results_tab)

    @staticmethod
    def location(item):
        path = item.get("path", "")
        row = item.get("row") or item.get("line")
        return f"{path}:{row}" if row else path

    def show_finding(self, _event=None):
        selected = self.finding_table.selection()
        self.finding_text.set(self.finding_details.get(selected[0], "") if selected else "")

    def export(self):
        if self.report is None:
            return
        target = self.file_dialog.asksaveasfilename(
            parent=self.window, title="Export scan report", initialfile="evalproof_report.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
        )
        if not target:
            return
        path = Path(target).resolve()
        if path in {(self.root / item).resolve() for item in self.paths}:
            self.message_box.showerror("Choose a different location", "The selected path is a scan input.", parent=self.window)
            return
        try:
            write_json_report(path, self.report)
        except OSError as error:
            self.message_box.showerror("Export failed", str(error), parent=self.window)
            return
        self.status.set("JSON report exported")


def launch():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
        window = tk.Tk()
    except (ImportError, RuntimeError) as error:
        print(f"Could not start the desktop app: {error}", file=sys.stderr)
        return 4
    except tk.TclError as error:
        print(f"Could not start the desktop app: {error}", file=sys.stderr)
        return 4
    Desktop(window, tk, ttk, (filedialog, messagebox))
    window.mainloop()
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        raise SystemExit(_worker(sys.argv[2:]))
    raise SystemExit(launch())
