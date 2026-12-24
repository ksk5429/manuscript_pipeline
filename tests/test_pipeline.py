"""Tests for pipeline.py with stand-in engines (no other repository, no API).

Run: python tests/test_pipeline.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import pipeline  # noqa: E402

# The variable FAKE_FAILS names a stand-in that must fail.
# A stand-in ai_style_checker: fails like the real one if the file is not found.
FAKE_CHECKER = r'''
import json, os, sys
from pathlib import Path
if os.environ.get("FAKE_FAILS") == "checker":
    sys.exit("checker is broken")
if not Path(sys.argv[1]).is_file():
    print(f"Input not found: {sys.argv[1]}", file=sys.stderr)
    sys.exit(1)
print(json.dumps({
    "ai_score": {"score": 12.0, "label": "Very likely human-written", "breakdown": {}},
    "results": [{"checker": "ai_patterns", "issues": [{
        "severity": "warning", "line": 3, "message": "Zero-information filler phrase",
        "match": "It is worth noting that", "context": "It is worth noting that X is Y.",
        "suggestion": ""}, {
        "severity": "warning", "line": 3, "message": "Second flag of the same sentence",
        "match": "worth", "context": "It is worth noting that X is Y.", "suggestion": ""}, {
        "severity": "warning", "line": 3, "message": "Filler", "match": "Moreover",
        "context": "Moreover, Z.", "suggestion": ""}]}],
}))
'''

# A stand-in sentence_evolver: records its arguments and the flags that it was given.
FAKE_EVOLVER = r'''
import json, os, sys
from pathlib import Path
if os.environ.get("FAKE_FAILS") == "evolver":
    sys.exit("evolver is broken")
args = sys.argv[1:]
Path(__file__).with_name("args.json").write_text(json.dumps(args))
if "--from-checker" in args:
    report = json.loads(Path(args[args.index("--from-checker") + 1]).read_text(encoding="utf-8"))
    Path(__file__).with_name("flags.json").write_text(json.dumps(
        [[i["context"], i["message"]] for i in report["results"][0]["issues"]]))
print(json.dumps([{"original": "It is worth noting that X is Y.", "evolved": "X is Y.",
                   "issue_flags": [], "round1": [], "round2": [], "aggregator_reasoning": ""}]))
if os.environ.get("FAKE_FAILS") == "API behind the evolver":  # after the first sentence
    sys.exit("API behind the evolver is broken")
'''

# A stand-in publishing_engine: writes one file.
FAKE_RENDERER = r'''
import os, sys
from pathlib import Path
if os.environ.get("FAKE_FAILS") == "renderer":
    sys.exit("renderer is broken")
out = Path(sys.argv[1]) / "_output"
out.mkdir(exist_ok=True)
(out / "new.docx").write_text("docx")
'''

MANUSCRIPT = "---\ntitle: Demo\n---\n\n# Intro\n\nIt is worth noting that X is Y.\n"


def _engines(root: Path) -> tuple[Path, Path]:
    checker = root / "engines" / "ai_style_checker"
    evolver = root / "engines" / "sentence_evolver"
    for d, code in ((checker, FAKE_CHECKER), (evolver, FAKE_EVOLVER)):
        d.mkdir(parents=True)
        (d / "cli.py").write_text(code, encoding="utf-8")
    (root / "demo").mkdir()
    (root / "demo" / "manuscript.qmd").write_text(MANUSCRIPT, encoding="utf-8")
    return checker, evolver


def _all_engines(root: Path) -> list[str]:
    """Write all three stand-ins; return the options that name them, relative to `root`."""
    _engines(root)
    engine = root / "engines" / "publishing_engine" / "engine"
    engine.mkdir(parents=True)
    (engine / "render_paper.py").write_text(FAKE_RENDERER, encoding="utf-8")
    return ["--checker-path", "engines/ai_style_checker", "--evolver-path",
            "engines/sentence_evolver", "--engine-path", "engines/publishing_engine"]


def _run(args: list[str], cwd: Path, fails: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO / "pipeline.py"), *args],
        cwd=str(cwd), capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONUTF8": "1", "FAKE_FAILS": fails},
    )


def _saved(root: Path) -> dict:
    return json.loads((root / "manuscript_protocol.json").read_text(encoding="utf-8"))


def test_relative_input_from_another_folder():
    """A relative manuscript path must reach the checker, which runs in its own folder."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checker, _ = _engines(root)
        out = _run(["demo/manuscript.qmd", "--check", "--checker-path", str(checker),
                    "-o", "proto.json"], cwd=root)
        assert "Score: 12.0/100" in out.stdout, out.stdout[-800:] + out.stderr[-800:]


def test_resume_then_evolve_offline():
    """--resume keeps the check results and adds the evolve stage."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checker, evolver = _engines(root)
        first = _run(["demo/manuscript.qmd", "--check", "--checker-path", str(checker),
                      "-o", "proto.json"], cwd=root)
        assert first.returncode == 0, first.stderr[-800:]
        other = root / "elsewhere"
        other.mkdir()
        second = _run(["--resume", str(root / "proto.json"), "--evolve", "--offline",
                       "--evolver-path", str(evolver), "-o", "proto2.json"], cwd=other)
        assert second.returncode == 0, second.stdout[-800:] + second.stderr[-800:]
        data = json.loads((other / "proto2.json").read_text(encoding="utf-8"))
        assert data["stages_completed"] == ["check", "evolve"]
        assert data["ai_score"] == 12.0
        assert data["evolved_sentences"][0]["evolved"] == "X is Y."


def test_api_mode_default_model_is_current():
    """The retired claude-sonnet-4-20250514 must not be passed to sentence_evolver."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checker, evolver = _engines(root)
        out = _run(["demo/manuscript.qmd", "--check", "--evolve",
                    "--checker-path", str(checker), "--evolver-path", str(evolver),
                    "-o", "proto.json"], cwd=root)
        assert out.returncode == 0, out.stdout[-800:] + out.stderr[-800:]
        args = json.loads((evolver / "args.json").read_text(encoding="utf-8"))
        assert args[args.index("--model") + 1] == "claude-sonnet-5-6", args


def test_find_engine_finds_publishing_engine():
    """publishing_engine has no cli.py; auto-discovery must still find it."""
    with tempfile.TemporaryDirectory() as tmp:
        engine = Path(tmp) / "publishing_engine" / "engine"
        engine.mkdir(parents=True)
        (engine / "render_paper.py").write_text("", encoding="utf-8")
        old = os.environ.get("ENGINES_DIR")
        os.environ["ENGINES_DIR"] = tmp
        try:
            found = pipeline._find_engine("publishing_engine")
        finally:
            if old is None:
                os.environ.pop("ENGINES_DIR")
            else:
                os.environ["ENGINES_DIR"] = old
        assert found is not None, "publishing_engine not found"
        assert (found / "engine" / "render_paper.py").exists()


def test_full_chain_with_relative_engine_paths():
    """Each engine runs in its own folder, so its path must be made absolute, too."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        engines = _all_engines(root)
        (root / "demo" / "_output").mkdir()
        (root / "demo" / "_output" / "old.docx").write_text("from an earlier run")
        out = _run(["demo/manuscript.qmd", "--check", "--evolve", "--offline", "--render",
                    "--report", "report.md", *engines], cwd=root)
        assert out.returncode == 0, out.stdout[-800:] + out.stderr[-800:]
        data = _saved(root)
        assert data["stages_completed"] == ["check", "evolve", "render"]
        assert [Path(p).name for p in data["render_outputs"]] == ["new.docx"]
        assert "X is Y." in (root / "report.md").read_text(encoding="utf-8")
        assert (root / "demo" / "manuscript.qmd").read_text(encoding="utf-8") == MANUSCRIPT


def test_all_flags_of_a_sentence_reach_the_evolver():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        engines = _all_engines(root)
        flags = root / "engines" / "sentence_evolver" / "flags.json"
        command = ["demo/manuscript.qmd", "--check", "--evolve", *engines]
        for mode in (["--offline"], []):
            _run([*command, *mode], cwd=root)
            assert json.loads(flags.read_text()) == [
                ["It is worth noting that X is Y.", "Zero-information filler phrase"],
                ["It is worth noting that X is Y.", "Second flag of the same sentence"],
                ["Moreover, Z.", "Filler"]], mode
            _run([*command, *mode, "--max-sentences", "1"], cwd=root)
            assert {s for s, _ in json.loads(flags.read_text())} == {
                "It is worth noting that X is Y."}, mode


def test_threshold_blocks_rendering():
    """The score of the stand-in is 12. The gate also holds with --evolve and --resume."""
    for extra in (["--threshold", "10"], ["--threshold", "0"],
                  ["--evolve", "--offline", "--threshold", "10"]):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engines = _all_engines(root)
            new = root / "demo" / "_output" / "new.docx"
            out = _run(["demo/manuscript.qmd", "--check", "--render", *extra, *engines], cwd=root)
            assert out.returncode == 1 and "BLOCKED" in out.stdout, extra
            assert not new.exists(), extra
            assert ("evolve" in _saved(root)["stages_completed"]) == ("--evolve" in extra)

            resume = ["--resume", "manuscript_protocol.json", "--render", *engines, "--threshold"]
            assert _run([*resume, "10"], cwd=root).returncode == 1
            assert not new.exists()
            assert _run([*resume, "20"], cwd=root).returncode == 0
            assert new.exists()


def test_failed_stage_ends_with_exit_code_1():
    """A broken engine is not a score of zero, and the results so far are kept."""
    for broken, done in (("checker", ["of an earlier run"]), ("evolver", ["check"]),
                         ("API behind the evolver", ["check", "evolve"]),
                         ("renderer", ["check", "evolve"])):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engines = _all_engines(root)
            (root / "manuscript_protocol.json").write_text(
                '{"stages_completed": ["of an earlier run"]}', encoding="utf-8")
            out = _run(["demo/manuscript.qmd", "--check", "--evolve", "--offline", "--render",
                        "--threshold", "40", *engines], cwd=root, fails=broken)
            assert out.returncode == 1, broken
            assert f"{broken} is broken" in out.stderr, out.stderr[-800:]
            assert _saved(root)["stages_completed"] == done, broken
            assert len(_saved(root).get("evolved_sentences", [])) == done.count("evolve"), broken
            assert not (root / "demo" / "_output" / "new.docx").exists()


def test_failed_run_keeps_the_files_of_another_run():
    """--resume writes to manuscript_protocol.json, which can hold a different run."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        engines = _all_engines(root)
        first = _run(["demo/manuscript.qmd", "--check", "-o", "first.json", *engines], cwd=root)
        assert first.returncode == 0, first.stderr[-800:]
        others = {root / name: f"another {name}" for name in ("manuscript_protocol.json", "report.md")}
        for path, content in others.items():
            path.write_text(content, encoding="utf-8")
        for broken, args in (("checker", ["--resume", "first.json", "--check"]),
                             ("evolver", ["--resume", "first.json", "--evolve", "--offline"]),
                             ("", ["demo/manuscript.qmd", "--evolve", "--offline"])):
            out = _run([*args, "--report", "report.md", *engines], cwd=root, fails=broken)
            assert out.returncode == 1, args
            for path, content in others.items():
                assert path.read_text(encoding="utf-8") == content, args


def test_wrong_input_stops_before_any_work():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        engines = _all_engines(root)
        (root / "demo" / "draft.qmd").write_text(MANUSCRIPT, encoding="utf-8")
        for args, message in (
            (["demo/draft.qmd", "--check", "--render", *engines], "not draft.qmd"),
            (["demo/manuscript.qmd", "--check", "--checker-path", "elsewhere"],
             "ai_style_checker not found"),
            (["demo/manuscript.qmd", "--check", "--render", *engines[:4], "--engine-path", "elsewhere"],
             "publishing_engine not found"),
            (["demo/manuscript.qmd", "--render", "--threshold", "40", *engines],
             "--threshold needs --check"),
            (["demo/manuscript.qmd", "--evolve", *engines], "--evolve needs --check"),
            (["demo/manuscript.qmd", "--check", *engines, "-o", "nowhere/proto.json"],
             "The folder of nowhere/proto.json does not exist"),
        ):
            out = _run(args, cwd=root)
            assert out.returncode == 1, args
            assert message in out.stderr, out.stderr[-800:]
        assert not (root / "manuscript_protocol.json").exists()


# ── Runner ────────────────────────────────────────────────────────────

def run_all():
    tests = [
        test_relative_input_from_another_folder,
        test_resume_then_evolve_offline,
        test_api_mode_default_model_is_current,
        test_find_engine_finds_publishing_engine,
        test_full_chain_with_relative_engine_paths,
        test_all_flags_of_a_sentence_reach_the_evolver,
        test_threshold_blocks_rendering,
        test_failed_stage_ends_with_exit_code_1,
        test_failed_run_keeps_the_files_of_another_run,
        test_wrong_input_stops_before_any_work,
    ]

    passed = 0
    failed = 0
    for test in tests:
        name = test.__name__
        try:
            test()
            passed += 1
            print(f"  PASS  {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
        except Exception as e:
            failed += 1
            print(f"  ERROR {name}: {type(e).__name__}: {e}")

    print(f"\n{passed} passed, {failed} failed out of {len(tests)} tests")
    return failed == 0


if __name__ == "__main__":
    print("Running manuscript_pipeline pipeline tests...\n")
    success = run_all()
    sys.exit(0 if success else 1)
