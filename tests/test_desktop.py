import json
import subprocess
import sys
import time

import pytest

from evalproof import cli
from evalproof.desktop import Desktop, PROGRESS_PREFIX, scan_arguments


RULE = "contamination.split_input_overlap"


def normalize(report_path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for key in ("started_at", "completed_at"):
        report["scan"].pop(key)
    return report


def test_literal_input_uses_no_discovery_and_stays_in_root(tmp_path, monkeypatch):
    root = tmp_path / "dataset"
    root.mkdir()
    path = root / "train-t\u00fcrk[01].jsonl"
    path.write_text('{"prompt":"first"}\n', encoding="utf-8")
    (root / "train-t\u00fcrk0.jsonl").write_bytes(b"\xff")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    output = tmp_path / "report.json"

    def forbidden(*_args):
        raise AssertionError("Explicit file mode must not walk sibling paths.")

    monkeypatch.setattr(cli, "discover_files", forbidden)
    assert cli.main(scan_arguments(root, [path, path.name], [RULE], output)) == 0
    report = normalize(output)
    assert [artifact["path"] for artifact in report["scan"]["artifacts"]] == [path.name]
    assert not report["diagnostics"]
    assert cli.main(scan_arguments(root, [outside], [RULE], output)) == 2
    assert cli.main(scan_arguments(root, ["missing.jsonl"], [RULE], output)) == 4
    assert normalize(output) == report


def test_gui_worker_matches_cli_for_literal_selection_and_emits_progress(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    source = root / "train-p\u00e7[2].jsonl"
    source.write_text('{"prompt":"valid"}\n', encoding="utf-8")
    (root / "test.jsonl").write_bytes(b"\xff")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"artifacts": [
        {"path": source.name, "roles": ["training_dataset"], "split": "train", "model_input": {"fields": ["prompt"]}},
        {"path": "test.jsonl", "roles": ["evaluation_dataset"], "split": "test", "model_input": {"fields": ["prompt"]}},
    ]}), encoding="utf-8")
    cli_report, desktop_report = tmp_path / "cli.json", tmp_path / "desktop.json"
    assert cli.main(scan_arguments(root, [source], [RULE], cli_report, config)) == 0
    desktop = subprocess.run(
        [sys.executable, "-m", "evalproof.desktop", "--worker",
         *scan_arguments(root, [source], [RULE], desktop_report, config)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert desktop.returncode == 0, desktop.stderr
    events = [json.loads(line[len(PROGRESS_PREFIX):]) for line in desktop.stdout.splitlines()
              if line.startswith(PROGRESS_PREFIX)]
    assert [event["stage"] for event in events] == ["index", "index", "rules", "report"]
    assert events[1]["path"] == source.name
    assert normalize(cli_report) == normalize(desktop_report)
    assert normalize(desktop_report)["scan"]["rule_coverage"][RULE]["pairs"][1]["reason"] == "missing_split"


def test_tk_workflow_selects_maps_runs_exports_and_cancels(tmp_path):
    tk = pytest.importorskip("tkinter")
    from tkinter import ttk

    try:
        window = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")

    root = tmp_path / "Veri k\u00fcmesi"
    root.mkdir()
    (root / "train.jsonl").write_text('{"prompt":"same configured input","id":1}\n', encoding="utf-8")
    (root / "test-[\u00e7].jsonl").write_text('{"prompt":"same configured input","id":2}\n', encoding="utf-8")
    output = tmp_path / "export.json"

    class Dialogs:
        @staticmethod
        def askdirectory(**_options):
            return str(root)

        @staticmethod
        def askopenfilenames(**_options):
            return (str(root / "test-[\u00e7].jsonl"),)

        @staticmethod
        def asksaveasfilename(**_options):
            return str(output)

        @staticmethod
        def showerror(*args, **_options):
            raise AssertionError(args)

    app = Desktop(window, tk, ttk, (Dialogs, Dialogs))

    def wait_for_scan():
        limit = time.monotonic() + 30
        while app.process is not None and time.monotonic() < limit:
            window.update()
            time.sleep(0.01)
        assert app.process is None

    try:
        window.geometry("760x570")
        window.update()
        app.choose_folder()
        for path, split in (("train.jsonl", "train"), ("test-[\u00e7].jsonl", "test")):
            app.input_table.selection_set(path)
            app.show_mapping()
            app.split.set(split)
            app.fields.set("prompt")
            app.apply_mapping()
        index = [rule.id for rule in app.rules].index(RULE)
        app.rule_list.selection_clear(0, "end")
        app.rule_list.selection_set(index)
        app.start()
        wait_for_scan()
        assert "CI threshold reached" in app.status.get()
        assert app.report["findings"][0]["rule_id"] == RULE
        first = app.finding_table.get_children()[0]
        assert app.finding_table.bbox(first), "The first finding must be visible at the minimum window size."
        first_pair = app.pair_table.get_children()[0]
        assert app.pair_table.item(first_pair)["values"][1:3] == ["train -> test", "1 / 1 / 1"]
        app.export()
        assert json.loads(output.read_text(encoding="utf-8")) == app.report

        app.start()
        app.cancel()
        wait_for_scan()
        assert app.status.get() == "Scan cancelled"
        assert app.report is None
        assert str(app.export_button["state"]) == "disabled"
        app.choose_files()
        assert app.paths == ["test-[\u00e7].jsonl"]
    finally:
        if app.process is not None:
            app.cancel()
            wait_for_scan()
        window.destroy()
