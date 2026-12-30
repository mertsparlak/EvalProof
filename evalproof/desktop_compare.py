"""Tk presentation for comparison reports produced by the CLI worker."""

from dataclasses import dataclass
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

from evalproof.cli import output_is_input
from evalproof.desktop_theme import ACCENT, BORDER, FONT, FOCUS, STRIPE, TEXT, insert_row


PAGE_SIZE = 100
CHANGES = "Changes & limits"
ALL = "All"
MEASUREMENT_LABELS = {
    "dataset.canonical_field_coverage": "Field coverage",
    "dataset.input_character_lengths": "Input length",
}


@dataclass(frozen=True)
class ComparisonView:
    title: str
    kind: str
    versions: tuple
    rows: list
    changed: list


def load_comparison(path):
    """Load once in the worker reader thread, not in the Tk callback."""
    with path.open(encoding="utf-8") as stream:
        report = json.load(stream)
    info = report["comparison"]
    kind = info["input_type"]
    if report["report_type"] != "comparison" or kind not in {"profile", "scan"}:
        raise ValueError("Unexpected comparison report type.")
    left, right = (info[side]["tool_version"] for side in ("baseline", "candidate"))
    rows = report["changes"]
    if kind == "scan":
        rows = sorted(rows, key=lambda row: row["type"] != "split_pair")
        changed = rows
    else:
        changed = [row for row in rows if _show_change(row)]
        changed.sort(key=lambda row: row["status"] == "comparable" and row["delta"] == 0)
    return ComparisonView(f"{kind.title()} comparison", kind, (left, right), rows, changed)


def _show_change(row):
    if row["type"] == "artifact":
        return row["status"] != "matched" or any(row[side]["index_status"] != "indexed"
                                                 for side in ("baseline", "candidate"))
    return row["status"] not in {"same", "comparable"} or row["delta"] not in (None, 0) or (
        row["baseline"]["population_count"] != row["candidate"]["population_count"]
    )


def _label(value):
    return value.replace("_", " ")


def _display_path(path, other):
    if path is None:
        return "No report selected"
    depth = 1
    while other is not None and path != other and depth < len(path.parts) and (
        path.parts[-depth:] == other.parts[-depth:]
    ):
        depth += 1
    return Path(*path.parts[-depth:]).as_posix()


def _number(value, unit):
    if value is None:
        return "Unavailable"
    if unit == "fraction":
        return f"{value:.2%}"
    if unit == "sha256":
        return "Fingerprint"
    return str(value)


def _delta(value, unit):
    if value is None:
        return "-"
    if unit == "fraction":
        return "0.00 pp" if value == 0 else f"{value * 100:+.2f} pp"
    return f"{value:+}" if value else "0"


def _pair_value(side):
    if side is None:
        return "Unavailable"
    if side["affected_target_ratio"] is None:
        return _label(side.get("reason", side["status"]))
    return f"{side['affected_target_rows']}/{side['target']['comparable_rows']} ({side['affected_target_ratio']:.2%})"


def describe_comparison_row(row):
    """Return the table cells and a short, selectable breakdown."""
    kind, status = row["type"], _label(row["status"])
    before, after = row["baseline"], row["candidate"]
    details = []
    impact = "-"
    if kind == "rule_observation":
        subject = row["rule_id"]
        values = ["Inactive" if val is None else str(val) for val in (before, after)]
        status = "Observed counts"
    elif kind == "split_pair":
        subject = " -> ".join(row["splits"])
        values = [_pair_value(item) for item in (before, after)]
        if row["delta"] is not None:
            impact = _delta(row["delta"]["affected_target_ratio"], "fraction")
        for title, item in zip(("Baseline", "Candidate"), (before, after)):
            if item and item["target"]:
                pop = item["target"]
                details.append(f"{title}: {pop['comparable_rows']} comparable / "
                               f"{pop['total_rows'] if pop['total_rows'] is not None else 'unknown'} total; "
                               f"{_label(item['status'])}")
        if groups := row["groups"]:
            details.append("Groups: " + ", ".join(f"{count} {_label(name)}"
                                                   for name, count in groups["counts"].items()))
            details.append(f"Retained groups with changed impact: {groups['retained_impact_changed']}")
            for state, samples in groups["representatives"].items():
                for sample in samples:
                    refs = " -> ".join(f"{side['finding_fingerprint']} ({side['affected_target_rows']} rows)"
                                       if side else "-"
                                       for side in (sample["baseline"], sample["candidate"]))
                    details.append(f"{_label(state)}: {refs}")
    elif kind == "artifact":
        subject = row["artifact_path"]
        values = [item["index_status"] if item else "Not in report" for item in (before, after)]
    else:
        metric = row["measurement_id"]
        label = MEASUREMENT_LABELS.get(metric) or metric.split(".", 1)[-1].replace("_", " ").capitalize()
        subject = f"{row['artifact_path']} | {label}"
        extras = [row["scope"].get("field"), row["component"]]
        subject += "".join(f" / {part}" for part in extras if part is not None)
        unit = row["unit"]
        values = [_number(item["value"], item.get("unit", unit)) if item else "Not in report"
                  for item in (before, after)]
        impact = _delta(row["delta"], unit)
        if row["status"] == "comparable":
            if row["delta"]:
                status = "Value changed"
            elif before["population_count"] != after["population_count"]:
                status = "Population changed"
            else:
                status = "Unchanged"
        for title, item in zip(("Baseline", "Candidate"), (before, after)):
            if item:
                details.append(f"{title}: n={item['population_count']}; {item['coverage']} coverage; "
                               f"{item['index_status']} artifact")
    if row.get("reasons"):
        details.append("Reasons: " + ", ".join(_label(reason) for reason in row["reasons"]))
    return (subject, *values, impact, status), "\n".join([subject, *details])


def _copy_report(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = None
    try:
        with source.open("rb") as stream, NamedTemporaryFile(dir=target.parent, delete=False) as output:
            scratch = Path(output.name)
            copyfileobj(stream, output)
        scratch.replace(target)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)


class ComparePanel:
    def __init__(self, desktop, frame):
        self.desktop = desktop
        self.view = self.scratch = None
        self.paths = [None, None]
        self.page = 0
        self.details = {}
        self.inspector_side = None
        tk, ttk = desktop.tk, desktop.ttk

        heading = ttk.Frame(frame)
        heading.pack(fill="x", pady=(0, 9))
        ttk.Label(heading, text="Compare reports", style="PageTitle.TLabel").pack(side="left")
        self.run_button = ttk.Button(heading, text="Compare", style="Accent.TButton", command=desktop.start_compare)
        self.run_button.pack(side="right")
        self.swap_button = ttk.Button(heading, text="Swap", command=self.swap)
        self.swap_button.pack(side="right", padx=(0, 6))

        selectors = ttk.Frame(frame)
        selectors.pack(fill="x", pady=(0, 10))
        self.labels, self.entries, self.choosers, self.versions = [], [], [], []
        for side, title in enumerate(("Baseline", "Candidate")):
            selectors.columnconfigure(side, weight=1, uniform="reports")
            source = ttk.Frame(selectors, style="Inset.TFrame", padding=(10, 7))
            source.grid(row=0, column=side, sticky="nsew", padx=(0, 4) if side == 0 else (4, 0))
            source.columnconfigure(0, weight=1)
            label = tk.StringVar(value="No report selected")
            version = tk.StringVar()
            ttk.Label(source, text=title, style="Inset.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))
            ttk.Label(source, textvariable=version, style="Inset.TLabel").grid(row=0, column=1, sticky="e")
            entry = ttk.Entry(source, textvariable=label, width=10, state="readonly")
            entry.grid(row=1, column=0, sticky="ew", padx=(0, 6))
            entry.bind("<FocusIn>", lambda _event, index=side: self.show_path(index, full=True))
            entry.bind("<FocusOut>", lambda _event, index=side: self.show_path(index))
            button = ttk.Button(source, text="Browse...", width=9, command=lambda index=side: self.choose(index))
            button.grid(row=1, column=1)
            self.labels.append(label)
            self.entries.append(entry)
            self.choosers.append(button)
            self.versions.append(version)

        ttk.Separator(frame).pack(fill="x")

        results_header = ttk.Frame(frame)
        results_header.pack(fill="x", pady=(7, 3))
        self.export_button = ttk.Button(results_header, text="Export JSON", command=self.export)
        self.export_button.pack(side="right")
        self.filter = tk.StringVar(value=CHANGES)
        self.filters = ttk.Frame(results_header)
        self.filter_buttons = []
        for mode in (CHANGES, ALL):
            button = ttk.Button(self.filters, text=mode, command=lambda value=mode: self.select_filter(value))
            button.pack(side="left", padx=(0, 3))
            self.filter_buttons.append(button)
        self.summary = tk.StringVar(value="No comparison results")
        summary = ttk.Label(results_header, textvariable=self.summary, style="Section.TLabel")
        summary.pack(side="left")
        self.filter_parent = results_header

        self.panes = ttk.Frame(frame)
        self.panes.pack(fill="both", expand=True)
        self.table_pane = ttk.Frame(self.panes)
        self.table = desktop.table(self.table_pane, ("Item", "Baseline", "Candidate", "Change", "Status"),
                                   (205, 76, 86, 73, 130), height=3,
                                   numeric=("Baseline", "Candidate", "Change"), stretch=("Item",))
        self.table.bind("<<TreeviewSelect>>", self.select_row)
        self.table.tag_configure("priority", foreground=ACCENT)

        pagination = ttk.Frame(self.table_pane)
        pagination.pack(fill="x")
        self.prev_button = ttk.Button(pagination, text="<", width=3, command=lambda: self.turn(-1))
        self.next_button = ttk.Button(pagination, text=">", width=3, command=lambda: self.turn(1))
        self.next_button.pack(side="right")
        self.prev_button.pack(side="right", padx=4)
        self.range = tk.StringVar()
        ttk.Label(pagination, textvariable=self.range, style="Muted.TLabel").pack(side="left")

        self.inspector = ttk.Frame(self.panes, style="Inspect.TFrame", padding=(10, 8))
        ttk.Label(self.inspector, text="Row details", style="InspectHeading.TLabel").pack(anchor="w")
        self.inspector_summary = ttk.Frame(self.inspector, style="Inspect.TFrame")
        self.item = tk.StringVar()
        self.context = tk.StringVar()
        item_label = ttk.Label(self.inspector_summary, textvariable=self.item, style="InspectHeading.TLabel",
                               wraplength=190)
        item_label.pack(fill="x", pady=(4, 2))
        context_label = ttk.Label(self.inspector_summary, textvariable=self.context, style="Inset.TLabel",
                                  wraplength=190)
        context_label.pack(fill="x")
        def wrap_inspector(event):
            for label in (item_label, context_label):
                label.configure(wraplength=max(120, event.width - 4))

        self.inspector_summary.bind("<Configure>", wrap_inspector)
        values = ttk.Frame(self.inspector_summary, style="Inspect.TFrame")
        values.pack(fill="x", pady=(9, 4))
        self.amounts = []
        for caption in ("Baseline", "Candidate"):
            cell = ttk.Frame(values, style="Inspect.TFrame")
            cell.pack(side="left", fill="x", expand=True)
            ttk.Label(cell, text=caption, style="Inset.TLabel").pack(anchor="w")
            amount = tk.StringVar()
            ttk.Label(cell, textvariable=amount, style="InspectValue.TLabel", wraplength=105).pack(anchor="w")
            self.amounts.append(amount)
        ttk.Separator(self.inspector_summary).pack(fill="x", pady=(3, 5))
        self.detail = tk.Text(self.inspector, height=4, width=23, wrap="word", state="disabled", font=(FONT, 9),
                              background=STRIPE, foreground=TEXT, borderwidth=0, padx=3, pady=4,
                              highlightthickness=1, highlightbackground=STRIPE, highlightcolor=FOCUS)
        scrollbar = ttk.Scrollbar(self.inspector, command=self.detail.yview)
        self.detail.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.detail.pack(side="left", fill="both", expand=True)
        self.resize_panes(0)
        self.panes.bind("<Configure>", lambda event: self.resize_panes(event.width))
        self.draw()
        self.set_busy(False)

    def resize_panes(self, width):
        scale = max(1, .75 * float(self.desktop.window.tk.call("tk", "scaling")))
        beside = width >= 880 * scale
        if beside == self.inspector_side:
            return
        self.inspector_side = beside
        self.panes.rowconfigure(0, weight=1)
        self.panes.columnconfigure(0, weight=1)
        self.panes.columnconfigure(1, minsize=round(226 * scale) if beside else 0)
        self.table_pane.grid(row=0, column=0, sticky="nsew")
        self.inspector.grid(row=0 if beside else 1, column=1 if beside else 0, sticky="nsew",
                            padx=(10 if beside else 0, 0), pady=(0 if beside else 7, 0))
        if beside:
            self.inspector_summary.pack(before=self.detail, fill="x")
        else:
            self.inspector_summary.pack_forget()
        self.select_row()

    def set_busy(self, busy):
        for control in self.choosers:
            control.configure(state="disabled" if busy else "normal")
        for control in (self.swap_button, self.run_button):
            control.configure(state="normal" if not busy and all(self.paths) else "disabled")
        self.export_button.configure(state="normal" if self.view and not busy else "disabled")
        if self.view and self.view.kind == "profile":
            self.filters.pack(side="right", padx=5)
        else:
            self.filters.pack_forget()

    def choose(self, role):
        if self.desktop.process is not None:
            return
        answer = self.desktop.file_dialog.askopenfilename(
            parent=self.desktop.window, title="Choose baseline report" if role == 0 else "Choose candidate report",
            filetypes=[("JSON reports", "*.json"), ("All files", "*")],
        )
        if answer and Path(answer) != self.paths[role]:
            self.paths[role] = Path(answer)
            self.update_selection()

    def swap(self):
        if self.desktop.process is None and all(self.paths):
            self.paths.reverse()
            self.update_selection()

    def update_selection(self):
        for role in range(2):
            self.show_path(role)
        self.clear()
        self.desktop.status.set("Ready to compare" if all(self.paths) else "Choose two reports")

    def show_path(self, role, *, full=False):
        path = self.paths[role]
        self.labels[role].set(str(path) if full and path is not None else _display_path(path, self.paths[1 - role]))
        self.entries[role].xview_moveto(1 if full else 0)

    def clear(self, message="No comparison results"):
        self.release()
        self.view = None
        self.summary.set(message)
        for version in self.versions:
            version.set("")
        self.page = 0
        self.draw()
        self.set_busy(self.desktop.process is not None)

    def release(self):
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None

    def show(self, view, path, scratch):
        self.view, self.path, self.scratch = view, path, scratch
        self.filter.set(CHANGES if view.kind == "profile" else ALL)
        self.summary.set(view.title)
        for label, version in zip(self.versions, view.versions):
            label.set(f"v{version}")
        self.filter_changed()
        self.set_busy(False)

    def select_filter(self, value):
        self.filter.set(value)
        self.filter_changed()

    def filter_changed(self, _event=None):
        self.page = 0
        self.draw()

    def turn(self, step):
        self.page += step
        self.draw()

    def draw(self):
        self.table.delete(*self.table.get_children())
        self.details.clear()
        rows = ([] if self.view is None else self.view.rows if self.filter.get() == ALL else self.view.changed)
        self.page = max(0, min(self.page, (len(rows) - 1) // PAGE_SIZE))
        start = self.page * PAGE_SIZE
        first_changed = None
        for index, row in enumerate(rows[start:start + PAGE_SIZE]):
            values, details = describe_comparison_row(row)
            tag = "priority" if row["status"] == "not_comparable" or (
                row["type"] == "measurement" and row.get("delta") not in (None, 0)) else None
            key = insert_row(self.table, index, values, tag=tag)
            self.details[key] = (row, values, details)
            if tag and first_changed is None:
                first_changed = key
        if self.details:
            key = first_changed or next(iter(self.details))
            self.table.selection_set(key)
            self.table.focus(key)
        self.select_row()
        for mode, button in zip((CHANGES, ALL), self.filter_buttons):
            button.configure(style="Current.Nav.TButton" if self.filter.get() == mode else "TButton")
        self.prev_button.configure(state="normal" if start else "disabled")
        self.next_button.configure(state="normal" if start + PAGE_SIZE < len(rows) else "disabled")
        if rows:
            self.range.set(f"{start + 1}-{min(start + PAGE_SIZE, len(rows))} / {len(rows)} rows")
        elif self.view is None:
            self.range.set("")
        elif not self.view.rows:
            self.range.set("No comparable observations in the reports")
        else:
            self.range.set("No changes or coverage limits")

    def write_detail(self, text):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def select_row(self, _event=None):
        selected = self.table.selection()
        entry = self.details.get(selected[0]) if selected else None
        if entry is None:
            self.item.set("")
            self.context.set("")
            self.write_detail("")
            for amount in self.amounts:
                amount.set("")
            return
        row, (subject, baseline, candidate, change, status), details = entry
        scope, delimiter, item = subject.partition(" | ")
        self.item.set(item if delimiter else scope)
        self.context.set(scope if delimiter else row.get("rule_id", ""))
        for amount, value in zip(self.amounts, (baseline, candidate)):
            amount.set(value)
        if self.inspector_side:
            _, _, notes = details.partition("\n")
            header = status if change == "-" else f"{status}  |  {change}"
            details = f"{header}\n\n{notes}" if notes else header
        self.write_detail(details)

    def export(self):
        if self.view is None or self.desktop.process is not None:
            return
        ui = self.desktop
        target = ui.file_dialog.asksaveasfilename(
            parent=ui.window, title="Export comparison report", initialfile="evalproof_comparison.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
        )
        if not target:
            return
        try:
            destination = Path(target)
            if output_is_input(destination, self.paths):
                ui.message_box.showerror("Choose a different location", "The selected path is an input report.",
                                         parent=ui.window)
                return
            _copy_report(self.path, destination)
        except (OSError, RuntimeError) as error:
            ui.message_box.showerror("Export failed", str(error), parent=ui.window)
            return
        ui.status.set("Comparison JSON exported")
