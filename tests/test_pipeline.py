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

# A stand-in ai_style_checker: fails like the real one if the file is not found.
FAKE_CHECKER = r'''
import json, sys
from pathlib import Path
if not Path(sys.argv[1]).is_file():
    print(f"Input not found: {sys.argv[1]}", file=sys.stderr)
    sys.exit(1)
print(json.dumps({
    "ai_score": {"score": 12.0, "label": "Very likely human-written", "breakdown": {}},
    "results": [{"checker": "ai_patterns", "issues": [{
        "severity": "warning", "line": 3, "message": "Zero-information filler phrase",
        "match": "It is worth noting that", "context": "It is worth noting that X is Y.",
        "suggestion": ""}]}],
}))
'''

# A stand-in sentence_evolver: records its arguments.
FAKE_EVOLVER = r'''
import json, sys
from pathlib import Path
Path(__file__).with_name("args.json").write_text(json.dumps(sys.argv[1:]))
print(json.dumps([{"original": "It is worth noting that X is Y.", "evolved": "X is Y.",
                   "issue_flags": [], "round1": [], "round2": [], "aggregator_reasoning": ""}]))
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


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(REPO / "pipeline.py"), *args],
        cwd=str(cwd), capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONUTF8": "1"},
    )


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


# ── Runner ────────────────────────────────────────────────────────────

def run_all():
    tests = [
        test_relative_input_from_another_folder,
        test_resume_then_evolve_offline,
        test_api_mode_default_model_is_current,
        test_find_engine_finds_publishing_engine,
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
