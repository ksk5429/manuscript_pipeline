"""Manuscript Pipeline Orchestrator.

Chains three engines in sequence:
  1. ai_style_checker  -- detect AI writing patterns
  2. sentence_evolver  -- rewrite flagged sentences
  3. publishing_engine -- render publication-quality DOCX

Each stage is optional. The protocol JSON tracks state between stages.

Usage:
    # Full pipeline
    python pipeline.py manuscript.qmd --check --evolve --render

    # Check only (generates protocol + report)
    python pipeline.py manuscript.qmd --check

    # Check + evolve (no render)
    python pipeline.py manuscript.qmd --check --evolve

    # Resume from existing protocol
    python pipeline.py --resume protocol.json --evolve --render

    # Set paths to engine repos
    python pipeline.py manuscript.qmd --check --evolve \\
        --checker-path /path/to/ai_style_checker \\
        --evolver-path /path/to/sentence_evolver \\
        --engine-path  /path/to/publishing_engine

    # Check with threshold gate (block render if AI score > 40)
    python pipeline.py manuscript.qmd --check --render --threshold 40
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

from protocol import ManuscriptProtocol


def _find_engine(name: str, explicit_path: str | None = None) -> Path | None:
    """Locate an engine directory: the given path, or else the common locations."""
    here = Path(__file__).parent
    candidates = [Path(explicit_path)] if explicit_path else [
        here.parent / name,                      # sibling directory
        here / name,                              # subdirectory
        Path.home() / name,                       # home directory
        Path(os.environ.get("ENGINES_DIR", "")) / name,  # env var
    ]
    # ai_style_checker and sentence_evolver have cli.py; publishing_engine has engine/render_paper.py
    for c in candidates:
        if c.exists() and ((c / "cli.py").exists() or (c / "engine" / "render_paper.py").exists()):
            return c.resolve()  # absolute, because each engine runs in its own folder
    return None


def _run_checker(
    qmd_path: Path,
    checker_path: Path,
    checkers: str | None = None,
) -> dict:
    """Run ai_style_checker and return JSON output."""
    cmd = [
        sys.executable,
        str(checker_path / "cli.py"),
        str(qmd_path),
        "--format", "json",
    ]
    if checkers:
        cmd.extend(["--checkers", checkers])

    result = subprocess.run(
        cmd,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(checker_path),
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=120,
    )

    if result.returncode != 0:
        print(f"  [WARN] Checker exited with code {result.returncode}", file=sys.stderr)
        if result.stderr:
            print(f"  stderr: {result.stderr[:300]}", file=sys.stderr)

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        print(f"  [ERROR] Checker output not valid JSON", file=sys.stderr)
        print(f"  stdout: {result.stdout[:200]}", file=sys.stderr)
        return {}


def _run_evolver(
    flagged_sentences: list[tuple[str, list[str]]],
    evolver_path: Path,
    options: list[str],
) -> tuple[list[dict], bool]:
    """Run sentence_evolver on flagged sentences. Return its JSON output and whether it finished."""
    # The evolver reads the format of ai_style_checker
    report = {
        "results": [{
            "checker": "pipeline",
            "issues": [
                {"severity": "warning", "message": message, "context": sentence}
                for sentence, messages in flagged_sentences
                for message in messages
            ],
        }]
    }

    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "flagged.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")

        # stderr goes to the terminal: it shows the progress and the API errors.
        # No time limit: one sentence takes up to 21 API calls.
        result = subprocess.run(
            [
                sys.executable,
                str(evolver_path / "cli.py"),
                "--from-checker", str(report_path),
                "--max-sentences", str(len(flagged_sentences)),
                "--format", "json",
                *options,
            ],
            stdout=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            cwd=str(evolver_path),
            env={**os.environ, "PYTHONUTF8": "1"},
        )

    try:
        return json.loads(result.stdout), result.returncode == 0
    except json.JSONDecodeError:
        print("  [ERROR] Evolver output not valid JSON", file=sys.stderr)
        return [], False


def _run_renderer(qmd_path: Path, engine_path: Path) -> list[str]:
    """Run publishing_engine and return the DOCX files that it wrote."""
    # The publishing_engine expects a paper directory, not a single file.
    # We pass the parent directory of the .qmd file.
    paper_dir = qmd_path.parent
    output_dir = paper_dir / "_output"
    before = {f: f.stat().st_mtime_ns for f in output_dir.glob("*.docx")}

    cmd = [
        sys.executable,
        str(engine_path / "engine" / "render_paper.py"),
        str(paper_dir),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(engine_path),
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=120,
    )

    if result.returncode != 0:
        print(f"  [ERROR] Renderer failed:", file=sys.stderr)
        print(f"  {result.stderr[-500:]}", file=sys.stderr)
        return []

    # Leave out files from earlier runs
    return [str(f) for f in sorted(output_dir.glob("*.docx"))
            if f.stat().st_mtime_ns != before.get(f)]


def main() -> None:
    # Keep the messages in order when the output goes to a file, and never stop at a
    # character that the local code page lacks
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True, errors="replace")

    parser = argparse.ArgumentParser(
        prog="manuscript_pipeline",
        description="Orchestrate ai_style_checker + sentence_evolver + publishing_engine",
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=str,
        help="Path to manuscript.qmd file",
    )

    # Stage flags
    parser.add_argument("--check", action="store_true", help="Run ai_style_checker")
    parser.add_argument("--evolve", action="store_true", help="Run sentence_evolver")
    parser.add_argument("--render", action="store_true", help="Run publishing_engine")

    # Resume from protocol
    parser.add_argument("--resume", type=str, help="Resume from existing protocol JSON")

    # Engine paths
    parser.add_argument("--checker-path", type=str, help="Path to ai_style_checker repo")
    parser.add_argument("--evolver-path", type=str, help="Path to sentence_evolver repo")
    parser.add_argument("--engine-path", type=str, help="Path to publishing_engine repo")

    # Check options
    parser.add_argument("--threshold", type=float,
                        help="If the AI score exceeds this, do not render and end with exit code 1")
    parser.add_argument("--checkers", type=str, help="Comma-separated checker names")

    # Evolve options
    parser.add_argument("--offline", action="store_true", help="Use offline evolver (no API)")
    parser.add_argument("--personas", type=str, help="Comma-separated persona names")
    parser.add_argument("--no-delphi", action="store_true", help="Skip Delphi round")
    parser.add_argument("--model", type=str, default="claude-sonnet-5-6",
                        help="Claude model passed to sentence_evolver (default: claude-sonnet-5-6)")
    parser.add_argument("--max-sentences", type=int,
                        help="Max sentences to evolve (default: 10 with the API, all with --offline)")
    parser.add_argument("--min-severity", type=str, default="warning",
                        choices=["info", "warning", "error", "critical"])

    # Output
    parser.add_argument("-o", "--output", type=str, help="Protocol output path")
    parser.add_argument("--report", type=str, help="Markdown report output path")

    args = parser.parse_args()

    # ── Load or create protocol ───────────────────────────────────
    if args.resume:
        proto = ManuscriptProtocol.load(args.resume)
        qmd_path = Path(proto.source_path)
        if not qmd_path.exists():
            print(f"Source file no longer exists: {proto.source_path}", file=sys.stderr)
            sys.exit(1)
        print(f"Resumed protocol: {proto.summary()}")
    elif args.input:
        # Absolute path: each engine runs as a subprocess in its own folder
        qmd_path = Path(args.input).resolve()
        if not qmd_path.exists():
            print(f"File not found: {args.input}", file=sys.stderr)
            sys.exit(1)
        proto = ManuscriptProtocol.from_qmd(qmd_path)
        print(f"Created protocol from: {qmd_path.name}")
    else:
        parser.print_help()
        sys.exit(1)

    if not any([args.check, args.evolve, args.render]):
        print("\nNo stages specified. Use --check, --evolve, and/or --render.")
        sys.exit(1)

    # ── Stop early, before any work, if something is missing ──────
    if args.threshold is not None and not args.check and "check" not in proto.stages_completed:
        sys.exit("  [ERROR] --threshold needs --check, or a resumed protocol that holds a check")
    if args.evolve and not args.check and "check" not in proto.stages_completed:
        sys.exit("  [ERROR] --evolve needs --check, or a resumed protocol that holds a check")
    if args.render and qmd_path.name != "manuscript.qmd":
        sys.exit("  [ERROR] publishing_engine renders the file manuscript.qmd of a folder, "
                 f"not {qmd_path.name}")
    for path in (args.output, args.report):
        if path and not Path(path).parent.is_dir():
            sys.exit(f"  [ERROR] The folder of {path} does not exist")
    engines: dict[str, Path] = {}
    for wanted, name, option, explicit_path in (
        (args.check, "ai_style_checker", "--checker-path", args.checker_path),
        (args.evolve, "sentence_evolver", "--evolver-path", args.evolver_path),
        (args.render, "publishing_engine", "--engine-path", args.engine_path),
    ):
        if wanted:
            path = _find_engine(name, explicit_path)
            if path is None:
                sys.exit(f"  [ERROR] {name} not found. Clone it beside this folder or use {option}")
            engines[name] = path

    output_path = args.output or "manuscript_protocol.json"
    at_start = deepcopy(proto)

    def finish(exit_code: int) -> None:
        """Save what was done so far, write the report, and stop."""
        if exit_code and proto == at_start:
            sys.exit(exit_code)  # nothing was done: keep the files of an earlier run
        proto.save(output_path)
        print(f"\n{'='*60}")
        print(f"  {proto.summary()}")
        print(f"  Protocol saved: {output_path}")
        print(f"{'='*60}\n")
        if args.report:
            _generate_report(proto, args.report)
            print(f"  Report saved: {args.report}")
        sys.exit(exit_code)

    # ── Stage 1: Check ────────────────────────────────────────────
    if args.check:
        print(f"\n{'='*60}")
        print(f"  STAGE 1: AI Style Check")
        print(f"{'='*60}")

        checker_output = _run_checker(qmd_path, engines["ai_style_checker"], args.checkers)
        if not checker_output:
            print("  [ERROR] No checker output received", file=sys.stderr)
            finish(1)

        proto.add_style_check(checker_output)
        proto.save(output_path)
        print(f"  Score: {proto.ai_score}/100 -- {proto.ai_label}")
        print(f"  Flags: {len(proto.style_flags)} total")

        # Count by severity
        sev_counts: dict[str, int] = {}
        for f in proto.style_flags:
            sev_counts[f.severity] = sev_counts.get(f.severity, 0) + 1
        for sev in ["critical", "error", "warning", "info"]:
            if sev in sev_counts:
                print(f"    [{sev.upper()}]: {sev_counts[sev]}")

    # Threshold gate
    blocked = args.threshold is not None and proto.ai_score > args.threshold
    if blocked:
        print(f"\n  BLOCKED: AI score {proto.ai_score} exceeds threshold {args.threshold}")
        if not args.evolve:
            finish(1)

    # ── Stage 2: Evolve ───────────────────────────────────────────
    if args.evolve:
        print(f"\n{'='*60}")
        print(f"  STAGE 2: Sentence Evolution")
        print(f"{'='*60}")

        flagged = proto.get_flagged_sentences(min_severity=args.min_severity)
        print(f"  Flagged sentences: {len(flagged)}")

        limit = args.max_sentences
        if limit is None:
            limit = len(flagged) if args.offline else 10
        if len(flagged) > limit:
            print(f"  Evolving the first {limit}; --max-sentences sets the limit")
            flagged = flagged[:limit]

        if flagged:
            if args.offline:
                print(f"  Mode: offline (rule-based)")
                options = ["--offline"]
            else:
                print(f"  Mode: API ({args.model})")
                print(f"  Personas: {args.personas or 'all 10'}")
                print(f"  Delphi: {'disabled' if args.no_delphi else 'enabled'}")
                options = ["--model", args.model]
                if args.personas:
                    options.extend(["--personas", args.personas])
                if args.no_delphi:
                    options.append("--no-delphi")

            evolver_output, finished = _run_evolver(flagged, engines["sentence_evolver"], options)
            if evolver_output:
                proto.add_evolution(evolver_output)
                proto.save(output_path)
                n_evolved = len(proto.evolved_sentences)
                changed = sum(1 for e in proto.evolved_sentences if e.original != e.evolved)
                print(f"  Evolved: {n_evolved} sentences ({changed} changed)")
                print(f"  These are suggestions in {output_path}; {qmd_path.name} is not changed")
            if not finished or not evolver_output:
                print(f"  [ERROR] The evolver stopped after {len(evolver_output)} of {len(flagged)} "
                      "sentences", file=sys.stderr)
                finish(1)
        else:
            print("  No sentences to evolve (no flags at minimum severity)")

    # ── Stage 3: Render ───────────────────────────────────────────
    if args.render:
        print(f"\n{'='*60}")
        print(f"  STAGE 3: DOCX Rendering")
        print(f"{'='*60}")

        if blocked:
            print("  Not rendered: the AI score exceeds the threshold")
            finish(1)

        outputs = _run_renderer(qmd_path, engines["publishing_engine"])
        if not outputs:
            print("  [ERROR] No DOCX files generated", file=sys.stderr)
            finish(1)

        proto.render_outputs = outputs
        if "render" not in proto.stages_completed:
            proto.stages_completed.append("render")
        print(f"  Generated {len(outputs)} DOCX files:")
        for out in outputs:
            print(f"    {Path(out).name}")

    finish(1 if blocked else 0)


def _generate_report(proto: ManuscriptProtocol, path: str) -> None:
    """Generate a Markdown pipeline report."""
    lines = [
        f"# Manuscript Pipeline Report",
        f"",
        f"**Source:** `{proto.source_path}`",
        f"**Date:** {proto.created_at}",
        f"**Stages:** {' > '.join(proto.stages_completed)}",
        f"",
    ]

    if "check" in proto.stages_completed:
        lines.extend([
            f"## AI Style Check",
            f"",
            f"**Score:** {proto.ai_score}/100 -- {proto.ai_label}",
            f"**Total flags:** {len(proto.style_flags)}",
            f"",
        ])
        if proto.ai_score_breakdown:
            lines.append("| Checker | Contribution |")
            lines.append("|---------|-------------|")
            for checker, contrib in sorted(proto.ai_score_breakdown.items(), key=lambda x: -x[1]):
                lines.append(f"| {checker} | {contrib:.1f} |")
            lines.append("")

        # Top issues
        severe = [f for f in proto.style_flags if f.severity in ("error", "critical")]
        if severe:
            lines.append("### Critical/Error Issues")
            lines.append("")
            for flag in severe[:20]:
                lines.append(f"- **{flag.severity.upper()}** L{flag.line}: {flag.message}")
                if flag.suggestion:
                    lines.append(f"  - {flag.suggestion}")
            lines.append("")

    if "evolve" in proto.stages_completed:
        lines.extend([
            f"## Sentence Evolution",
            f"",
            f"**Evolved:** {len(proto.evolved_sentences)} sentences",
            f"",
        ])
        for i, es in enumerate(proto.evolved_sentences):
            lines.append(f"### Sentence {i + 1}")
            lines.append(f"- **Original:** {es.original}")
            lines.append(f"- **Evolved:** {es.evolved}")
            if es.flags:
                lines.append(f"- **Flags:** {', '.join(es.flags[:3])}")
            lines.append("")

    if proto.render_outputs:
        lines.extend([
            f"## Render Outputs",
            f"",
        ])
        for out in proto.render_outputs:
            lines.append(f"- `{Path(out).name}`")
        lines.append("")

    Path(path).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
