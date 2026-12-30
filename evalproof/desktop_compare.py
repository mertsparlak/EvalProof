"""Tk presentation for comparison reports produced by the CLI worker."""

from dataclasses import dataclass
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

from evalproof.cli import output_is_input
from evalproof.desktop_theme import BORDER, FONT, FOCUS, SURFACE, TEXT, insert_row


PAGE_SIZE = 100
CHANGES = "Changes & limits"
ALL = "All"


@dataclass(frozen=True)
class ComparisonView:
    title: str
    kind: str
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
    return ComparisonView(f"{kind.title()} comparison | Baseline {left} | Candidate {right}", kind, rows, changed)


def _show_change(row):
    if row["type"] == "artifact":
        return row["status"] != "matched" or any(row[side]["index_status"] != "indexed"
                                                 for side in ("baseline", "candidate"))
    return row["status"] not in {"same", "comparable"} or row["delta"] not in (None, 0) or (
        row["baseline"]["population_count"] != row["candidate"]["population_count"]
    )


def _label(value):
    return value.replace("_", " ")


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
        subject = f"{row['artifact_path']} | {row['measurement_id'].split('.', 1)[-1].replace('_', ' ')}"
        extras = [row["scope"].get("field"), row["component"]]
        subject += "".join(f" / {part}" for part in extras if part is not None)
        unit = row["unit"]
        values = [_number(item["value"], item.get("unit", unit)) if item else "Not in report"
                  for item in (before, after)]
        impact = _delta(row["delta"], unit)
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
        tk, ttk = desktop.tk, desktop.ttk
        selectors = ttk.Frame(frame)
        selectors.pack(fill="x")
        selectors.columnconfigure(1, weight=1)
        self.labels, self.entries, self.choosers = [], [], []
        for side, title in enumerate(("Baseline", "Candidate")):
            label = tk.StringVar(value="No report selected")
            ttk.Label(selectors, text=title, style="Muted.TLabel").grid(row=side, column=0, sticky="w", padx=(0, 12))
            entry = ttk.Entry(selectors, textvariable=label, state="readonly")
            entry.grid(row=side, column=1, sticky="ew", pady=2)
            button = ttk.Button(selectors, text="Choose JSON...", command=lambda index=side: self.choose(index))
            button.grid(row=side, column=2, padx=(6, 0), pady=2)
            self.labels.append(label)
            self.entries.append(entry)
            self.choosers.append(button)

        tools = ttk.Frame(frame)
        tools.pack(fill="x", pady=(7, 9))
        self.swap_button = ttk.Button(tools, text="Swap", command=self.swap)
        self.swap_button.pack(side="right")
        self.run_button = ttk.Button(tools, text="Compare reports", style="Accent.TButton", command=desktop.start_compare)
        self.run_button.pack(side="right", padx=(0, 6))
        ttk.Separator(frame).pack(fill="x", pady=(0, 8))

        results_header = ttk.Frame(frame)
        results_header.pack(fill="x", pady=(0, 4))
        self.export_button = ttk.Button(results_header, text="Export JSON", command=self.export)
        self.export_button.pack(side="right")
        self.filter = tk.StringVar(value=CHANGES)
        self.filter_box = ttk.Combobox(results_header, textvariable=self.filter, values=(CHANGES, ALL), width=15)
        self.filter_box.pack(side="right", padx=6)
        self.filter_box.bind("<<ComboboxSelected>>", self.filter_changed)
        self.summary = tk.StringVar(value="No comparison results")
        ttk.Label(results_header, textvariable=self.summary, style="Section.TLabel").pack(side="left")
        self.table = desktop.table(frame, ("Item", "Baseline", "Candidate", "Change", "Status"),
                                   (275, 92, 92, 83, 117), height=4,
                                   numeric=("Baseline", "Candidate", "Change"), stretch=("Item",))
        self.table.bind("<<TreeviewSelect>>", self.select_row)

        pagination = ttk.Frame(frame)
        pagination.pack(fill="x")
        self.prev_button = ttk.Button(pagination, text="<", width=3, command=lambda: self.turn(-1))
        self.next_button = ttk.Button(pagination, text=">", width=3, command=lambda: self.turn(1))
        self.next_button.pack(side="right")
        self.prev_button.pack(side="right", padx=4)
        self.range = tk.StringVar()
        ttk.Label(pagination, textvariable=self.range, style="Muted.TLabel").pack(side="right", padx=6)
        ttk.Label(pagination, text="Details", style="Muted.TLabel").pack(side="left")
        detail_frame = ttk.Frame(frame)
        detail_frame.pack(fill="x", pady=(4, 0))
        self.detail = tk.Text(detail_frame, height=4, wrap="word", state="disabled", font=(FONT, 9),
                              background=SURFACE, foreground=TEXT, borderwidth=0, padx=8, pady=5,
                              highlightthickness=1, highlightbackground=BORDER, highlightcolor=FOCUS)
        scrollbar = ttk.Scrollbar(detail_frame, command=self.detail.yview)
        self.detail.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.detail.pack(side="left", fill="x", expand=True)
        self.draw()
        self.set_busy(False)

    def set_busy(self, busy):
        for control in self.choosers:
            control.configure(state="disabled" if busy else "normal")
        for control in (self.swap_button, self.run_button):
            control.configure(state="normal" if not busy and all(self.paths) else "disabled")
        self.export_button.configure(state="normal" if self.view and not busy else "disabled")
        self.filter_box.configure(state="readonly" if self.view and self.view.kind == "profile" else "disabled")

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
        for label, entry, path in zip(self.labels, self.entries, self.paths):
            label.set(str(path) if path is not None else "No report selected")
            entry.xview_moveto(1)
        self.clear()
        self.desktop.status.set("Ready to compare" if all(self.paths) else "Choose two reports")

    def clear(self, message="No comparison results"):
        self.release()
        self.view = None
        self.summary.set(message)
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
        self.filter_changed()
        self.set_busy(False)

    def filter_changed(self, _event=None):
        self.page = 0
        self.draw()

    def turn(self, step):
        self.page += step
        self.draw()

    def draw(self):
        self.table.delete(*self.table.get_children())
        self.details.clear()
        self.write_detail("")
        rows = ([] if self.view is None else self.view.rows if self.filter.get() == ALL else self.view.changed)
        self.page = max(0, min(self.page, (len(rows) - 1) // PAGE_SIZE))
        start = self.page * PAGE_SIZE
        for index, row in enumerate(rows[start:start + PAGE_SIZE]):
            values, details = describe_comparison_row(row)
            key = insert_row(self.table, index, values)
            self.details[key] = details
        self.prev_button.configure(state="normal" if start else "disabled")
        self.next_button.configure(state="normal" if start + PAGE_SIZE < len(rows) else "disabled")
        if rows:
            self.range.set(f"{start + 1}-{min(start + PAGE_SIZE, len(rows))} / {len(rows)}")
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
        self.write_detail(self.details.get(selected[0], "") if selected else "")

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
