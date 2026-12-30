"""Run with an installed wheel's Python, from a directory outside the checkout."""

import argparse
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import tomllib

import evalproof


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parquet", action="store_true")
    parser.add_argument("--gui", action="store_true", help="Also exercise Tk and the desktop worker on a display.")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    assert not Path(evalproof.__file__).resolve().is_relative_to(repo)
    assert not Path.cwd().resolve().is_relative_to(repo)
    expected = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert evalproof.__version__ == importlib.metadata.version("evalproof") == expected
    executable = Path(sys.executable).with_name("evalproof.exe" if os.name == "nt" else "evalproof")
    def run(arguments, status):
        result = subprocess.run([str(executable), *map(str, arguments)], capture_output=True, text=True)
        assert result.returncode == status, result.stderr + result.stdout
        return result.stdout
    run(["--help"], 0)
    run(["profile", "--help"], 0)
    run(["compare", "--help"], 0)
    run(["gui", "--help"], 0)
    listing = run(["rules"], 0)
    ids = re.findall(r"^\[\d+\] (\S+)$", listing, flags=re.MULTILINE)
    assert len(ids) == 32 and ids == sorted(set(ids))
    run(["rules", "--unknown"], 2)
    with tempfile.TemporaryDirectory(prefix="evalproof-wheel-smoke-") as directory:
        root = Path(directory)
        for fixture, status in [("accuracy_audit/clean_project", 0), ("contaminated_project", 1)]:
            report_path = root / f"{status}.json"
            run(["scan", repo / "tests" / "fixtures" / fixture, "--json", "--output", report_path], status)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            assert report["tool"]["version"] == expected
            assert report["schema_version"] == "1.0"
        scan_comparison = json.loads(run(["compare", root / "0.json", root / "1.json", "--json"], 0))
        assert scan_comparison["comparison"]["input_type"] == "scan"
        assert scan_comparison["summary"]["rule_observation"] == {"observed_only": 32}
        project = root / "dataset"
        project.mkdir()
        profile_output = root / "profile.json"
        run(["profile", project, "--json", "--output", profile_output], 0)
        profile = json.loads(profile_output.read_text(encoding="utf-8"))
        assert profile["report_type"] == "profile" and "findings" not in profile
        assert profile["tool"]["version"] == expected
        comparison = json.loads(run(["compare", profile_output, profile_output, "--json"], 0))
        assert comparison["report_type"] == "comparison"
        assert comparison["tool"]["version"] == expected
        assert not comparison["changes"]
        output = root / "parquet-report.json"
        if args.parquet:
            import pyarrow as pa
            import pyarrow.parquet as pq
            table = pa.Table.from_pylist([{"id": "private-id", "prompt": "private prompt"}])
            pq.write_table(table, project / "train.parquet")
            pq.write_table(table, project / "eval.parquet")
            run(["scan", project, "--rules", "contamination.train_eval_overlap", "--json", "--output", output], 1)
            report = json.loads(output.read_text(encoding="utf-8"))
            assert len(report["findings"]) == 1
            assert report["diagnostics"] == []
            assert "private" not in json.dumps(report)
            run(["profile", project, "--json", "--output", profile_output], 0)
            profile = json.loads(profile_output.read_text(encoding="utf-8"))
            assert profile["summary"]["artifacts_profiled"] == 2
            assert all(a["index_status"] == "indexed" for a in profile["profile"]["artifacts"])
            assert profile["summary"]["measurements_total"] == 14
            assert all(m["value"] == 1 for m in profile["measurements"] if m["measurement_id"] == "dataset.row_count")
        else:
            assert importlib.util.find_spec("pyarrow") is None
            (project / "eval.parquet").write_bytes(b"reader intentionally unavailable")
            run(["scan", project, "--json", "--output", output], 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            assert report["findings"] == []
            assert [d["code"] for d in report["diagnostics"]] == ["artifact.optional_dependency_missing"]
        card_project = root / "card-dataset"
        card_project.mkdir()
        (card_project / "train.jsonl").write_text('{"prompt":"private example"}\n', encoding="utf-8")
        (card_project / "README.md").write_text("---\nlicense: private-license\n---\nprivate body", encoding="utf-8")
        (card_project / "evalproof.yaml").write_text(
            "include: [train.jsonl]\nartifacts:\n- path: train.jsonl\n  roles: [training_dataset]\n"
            "  provenance:\n    required: [license]\n    card: README.md\n", encoding="utf-8")
        card_output = root / "card-report.json"
        run(["scan", card_project, "--rules", "provenance.required_metadata_missing", "--json", "--output", card_output], 0)
        card_report = json.loads(card_output.read_text(encoding="utf-8"))
        assert not card_report["findings"] and not card_report["diagnostics"]
        assert "private" not in json.dumps(card_report)
        if args.gui:
            smoke_gui(root)
    print(f"Installed {expected} {'parquet' if args.parquet else 'base'} smoke passed outside checkout")


def smoke_gui(root):
    import tkinter as tk
    from tkinter import ttk

    from evalproof.desktop import Desktop

    dataset = root / "desktop-input"
    dataset.mkdir()
    chosen = dataset / "train-t\u00fcrk[1].jsonl"
    chosen.write_text('{"prompt":"selected fixture"}\n', encoding="utf-8")
    (dataset / "train-t\u00fcrk1.jsonl").write_bytes(b"\xff")
    scan_reports = (root / "0.json", root / "1.json")
    profile_project = root / "desktop-profile"
    profile_project.mkdir()
    profile_reports = tuple(root / f"desktop-profile-{side}.json" for side in ("before", "after"))
    for count, report in enumerate(profile_reports, 1):
        (profile_project / "train.jsonl").write_text('{"question":"fixture"}\n' * count, encoding="utf-8")
        assert main_for_smoke("profile", profile_project, "--json", "--output", report) == 0

    expected = root / "expected-comparison.json"
    exported = root / "exported-comparison.json"

    class Dialogs:
        @staticmethod
        def asksaveasfilename(**options):
            return str(exported)

        @staticmethod
        def showerror(title, message, **options):
            raise AssertionError(f"{title}: {message}")

    def wait(app):
        deadline = time.monotonic() + 30
        while app.process is not None and time.monotonic() < deadline:
            app.window.update()
            time.sleep(0.02)
        if app.process is not None:
            app.cancel()
            app.process.wait(timeout=5)
            raise AssertionError("Timed out waiting for the installed desktop worker.")

    window = tk.Tk()
    window.withdraw()
    app = None
    try:
        app = Desktop(window, tk, ttk, (Dialogs, Dialogs))
        app.open_inputs(dataset, [str(chosen)])
        app.start()
        wait(app)
        assert app.report["scan"]["artifacts"][0]["path"] == chosen.name
        assert len(app.report["scan"]["artifacts"]) == 1
        assert not app.report["diagnostics"]
        print("Installed Tk desktop scan passed")

        app.tabs.select(app.compare_tab)
        for kind, paths in (("profile", profile_reports), ("scan", scan_reports)):
            assert main_for_smoke("compare", *paths, "--json", "--output", expected) == 0
            app.compare.paths[:] = paths
            app.compare.update_selection()
            app.start_compare()
            wait(app)
            assert app.compare.view.kind == kind
            assert app.compare.table.get_children() and app.report is not None
            app.compare.export()
            assert exported.read_bytes() == expected.read_bytes()
        app.start_compare()
        app.cancel()
        wait(app)
        assert app.compare.view is None and app.status.get() == "Comparison cancelled"
        print("Installed Tk profile and scan comparisons, export parity, and cancellation passed")
    finally:
        if app is not None:
            app.compare.release()
            if app.scratch is not None:
                app.scratch.cleanup()
        window.destroy()
    reopened = tk.Tk()
    reopened.withdraw()
    Desktop(reopened, tk, ttk, (Dialogs, Dialogs)).close()
    print("Installed Tk desktop reopen passed")


def main_for_smoke(*args):
    from evalproof.cli import main

    return main(list(map(str, args)))


if __name__ == "__main__":
    main()
