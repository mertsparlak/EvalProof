import json
import os
from pathlib import Path
from threading import Event
import time

import pytest

from evalproof import cli, desktop
from evalproof.desktop_compare import ALL, describe_comparison_row, load_comparison


@pytest.fixture
def ui(tmp_path):
    tk = pytest.importorskip("tkinter")
    from tkinter import ttk

    try:
        window = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")

    class Dialogs:
        incoming = []
        errors = []
        output = tmp_path / "export.json"

        @classmethod
        def askopenfilename(cls, **kwargs):
            return cls.incoming.pop(0)

        @classmethod
        def asksaveasfilename(cls, **kwargs):
            return str(cls.output)

        @classmethod
        def showerror(cls, subject, message, **kwargs):
            cls.errors.append((subject, message))

    app = desktop.Desktop(window, tk, ttk, (Dialogs, Dialogs))
    window.geometry("760x570")
    window.update()
    app.tabs.select(app.compare_tab)
    window.update()
    assert not app.scan_controls.winfo_ismapped()
    yield app, Dialogs
    if app.process is not None:
        app.cancel()
        wait(app, lambda: app.process is None)
    if not app.closing:
        app.close()


def wait(app, stop):
    deadline = time.monotonic() + 20
    while not stop() and time.monotonic() < deadline:
        app.window.update()
        time.sleep(.01)
    assert stop()


def reports(tmp_path, kind):
    paths = []
    for index, name in enumerate(("eski", "yeni")):
        project = tmp_path / name
        project.mkdir()
        output = project / "rapor-[\u00e7].json"
        (project / "train.jsonl").write_text('{"question":"shared"}\n{"question":"new"}\n', encoding="utf-8")
        (project / "test.jsonl").write_text(
            ('{"question":"new"}\n' if index else '') + '{"question":"shared"}\n', encoding="utf-8"
        )
        if kind == "scan":
            rules = "contamination.split_input_overlap"
            config = project / "config.json"
            config.write_text(json.dumps({
                "include": ["train.jsonl", "test.jsonl"], "similarity": {"enabled": False},
                "artifacts": [{"path": f"{split}.jsonl", "split": split, "roles": [role],
                               "model_input": {"fields": ["question"]}}
                              for split, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))],
            }), encoding="utf-8")
            code = cli.main(["scan", str(project), "--config", str(config), "--rules", rules,
                             "--json", "--output", str(output)])
            assert code == 1
        else:
            assert cli.main(["profile", str(project), "--json", "--output", str(output)]) == 0
        paths.append(output)
    return paths


def choose(app, dialogs, paths):
    dialogs.incoming.extend(map(str, paths))
    for button in app.compare.choosers:
        button.invoke()


def test_profile_view_prioritizes_value_changes_without_changing_json(tmp_path):
    baseline, candidate = reports(tmp_path, "profile")
    output = tmp_path / "comparison.json"
    assert cli.main(["compare", str(baseline), str(candidate), "--json", "--output", str(output)]) == 0
    original = output.read_bytes()
    view = load_comparison(output)
    assert output.read_bytes() == original
    assert view.rows == json.loads(original)["changes"]
    changes = [row for row in view.changed if row.get("delta") not in (0, None)]
    populations = [row for row in view.changed if row.get("delta") == 0]
    assert changes and populations
    assert view.changed.index(changes[-1]) < view.changed.index(populations[0])
    assert describe_comparison_row(changes[0])[0][-1] == "Value changed"
    assert describe_comparison_row(populations[0])[0][-1] == "Population changed"


@pytest.mark.parametrize("kind", ["profile", "scan"])
def test_tk_compare_export_swap_and_keep_scan_state(tmp_path, ui, kind):
    app, dialogs = ui
    baseline, candidate = reports(tmp_path, kind)
    before = baseline.read_bytes()
    cli_report = tmp_path / "expected.json"
    assert cli.main(["compare", str(baseline), str(candidate), "--json", "--output", str(cli_report)]) == 0
    scan_state = {"unrelated": True}
    app.report = scan_state
    assert str(app.compare.run_button["state"]) == "disabled"
    choose(app, dialogs, [baseline, candidate])
    assert app.compare.labels[0].get() != app.compare.labels[1].get()
    app.compare.show_path(0, full=True)
    assert app.compare.labels[0].get() == str(baseline)
    app.compare.run_button.invoke()
    wait(app, lambda: app.process is None)
    assert app.report is scan_state
    assert app.compare.view.kind == kind
    assert app.compare.table.bbox(app.compare.table.get_children()[0])
    assert not app.compare.inspector_side
    app.compare.resize_panes(2000)
    assert app.compare.inspector_side and app.compare.item.get()
    app.compare.resize_panes(0)
    if kind == "profile":
        changed = next(row for row in app.compare.view.changed if row.get("measurement_id") == "dataset.row_count")
        assert describe_comparison_row(changed)[0][3] == "+1"
        assert "n=1" in describe_comparison_row(changed)[1]
    else:
        row = app.compare.view.rows[0]
        assert row["splits"] == ["train", "test"] and row["groups"]["counts"]["added"] == 1
        assert "1 added" in describe_comparison_row(row)[1]
        assert any("missing split" in describe_comparison_row(item)[0]
                   for item in app.compare.view.rows if item["type"] == "split_pair")

    app.compare.export_button.invoke()
    assert dialogs.output.read_bytes() == cli_report.read_bytes()
    dialogs.output = tmp_path / "hardlink.json"
    os.link(baseline, dialogs.output)
    app.compare.export_button.invoke()
    assert dialogs.errors[-1][1] == "The selected path is an input report."
    assert baseline.read_bytes() == dialogs.output.read_bytes() == before
    old_report = app.compare.path
    dialogs.incoming.append("")
    app.compare.choosers[0].invoke()
    assert app.compare.path == old_report and old_report.exists()
    app.compare.swap_button.invoke()
    assert app.compare.paths == [candidate, baseline]
    assert app.compare.view is None and not old_report.exists()
    assert str(app.compare.export_button["state"]) == "disabled"
    app.compare.run_button.invoke()
    wait(app, lambda: app.process is None)
    if kind == "profile":
        row = next(item for item in app.compare.view.changed if item.get("measurement_id") == "dataset.row_count")
        assert row["delta"] == -1
    else:
        assert app.compare.view.rows[0]["groups"]["counts"]["no_longer_observed"] == 1
    app.nav_buttons[app.tabs.tabs()[0]].invoke()
    app.window.update()
    assert app.scan_controls.winfo_ismapped() and app.report is scan_state
    assert app.nav_buttons[app.tabs.tabs()[0]]["style"] == "Current.Nav.TButton"


def test_tk_compare_mixed_invalid_and_oversized_inputs(tmp_path, ui):
    app, dialogs = ui
    profiles = reports(tmp_path, "profile")
    other = tmp_path / "scan-project"
    other.mkdir()
    scans = reports(other, "scan")
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    oversized = tmp_path / "too-large.json"
    with oversized.open("wb") as stream:
        stream.truncate(64 * 1024 * 1024 + 1)
    for path, reason in ((scans[0], "same type"), (invalid, "Invalid UTF-8 JSON"),
                         (oversized, "input limit"), (tmp_path / "missing.json", "could not be read")):
        choose(app, dialogs, [profiles[0], path])
        app.compare.run_button.invoke()
        wait(app, lambda: app.process is None)
        assert reason in dialogs.errors[-1][1]
        assert app.compare.view is None
        assert not tuple(app.compare.table.get_children())
        assert str(app.compare.export_button["state"]) == "disabled"
    assert not dialogs.output.exists()


def test_tk_paginates_and_remains_responsive_during_result_loading(tmp_path, ui, monkeypatch):
    app, dialogs = ui
    paths = reports(tmp_path, "profile")
    for path in paths:
        report = json.loads(path.read_bytes())
        artifact = report["profile"]["artifacts"][0]
        fields = [row for row in report["measurements"] if row["artifact_path"] == artifact["path"]]
        for number in range(150):
            name = f"shard-{number:03}.jsonl"
            report["profile"]["artifacts"].append({**artifact, "path": name})
            report["measurements"].extend({**row, "artifact_path": name} for row in fields)
        path.write_text(json.dumps(report), encoding="utf-8")
    choose(app, dialogs, paths)
    start, release = Event(), Event()
    load = desktop.load_comparison

    def slow(path):
        start.set()
        assert release.wait(10)
        return load(path)

    monkeypatch.setattr(desktop, "load_comparison", slow)
    try:
        app.compare.run_button.invoke()
        wait(app, start.is_set)
        responsive = []
        app.window.after(0, lambda: responsive.append(True))
        wait(app, lambda: responsive)
        assert str(app.run_button["state"]) == "disabled"
        app.cancel_button.invoke()
    finally:
        release.set()
    wait(app, lambda: app.process is None)
    assert app.status.get() == "Comparison cancelled"
    assert app.compare.view is None and all(app.compare.paths) and not dialogs.errors
    monkeypatch.setattr(desktop, "load_comparison", load)
    app.compare.run_button.invoke()
    wait(app, lambda: app.process is None)
    app.compare.filter.set(ALL)
    app.compare.filter_changed()
    assert len(app.compare.table.get_children()) == 100
    app.compare.next_button.invoke()
    assert app.compare.range.get().startswith("101-200 / ")
    app.compare.export_button.invoke()
    assert len(json.loads(Path(dialogs.output).read_bytes())["changes"]) > 200


def test_tk_close_cancels_active_comparison_and_cleans_output(tmp_path, ui):
    app, dialogs = ui
    choose(app, dialogs, reports(tmp_path, "profile"))
    app.compare.run_button.invoke()
    scratch = Path(app.scratch.name)
    app.close()
    wait(app, lambda: app.process is None)
    assert app.closing and not scratch.exists() and app.compare.view is None and not dialogs.errors
