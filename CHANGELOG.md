# Changelog

## Unreleased (2026-12-25)

### Fixed
- Default `--model` `claude-sonnet-4-20250514` (retired 15 June 2026) replaced by `claude-sonnet-5-6`
- Auto-discovery now finds publishing_engine (it has `engine/render_paper.py`, no `cli.py`)
- A relative manuscript path is made absolute before the engines run in their own folders
- A repeated check (e.g. after `--resume`) replaces the old flags instead of doubling them
- Relative `--checker-path`, `--evolver-path` and `--engine-path` work, and a wrong one is an error; a missing engine is reported before any work is done
- `--threshold` also blocks rendering together with `--evolve`, with a resumed protocol, and for the value 0
- Every flag of a sentence reaches sentence_evolver, not only the first; its progress and error messages are shown, and the time limit of 300 seconds is gone
- The render stage lists only the files that it wrote
- `--evolve` without a check, a missing folder for `-o` or `--report`: an error before any work. Before, the first replaced the protocol of an earlier run with an empty one, and the second lost the finished rewrites
- A repeated `--evolve` replaces the earlier rewrites of a sentence instead of listing them again; accepted ones stay
- A `---` inside the YAML header does not end it, a byte order mark does not hide it, and a header that cannot be read gives a warning
- `pip install .` works with current setuptools, PyYAML is a declared dependency, and the package version matches the release (2026.4.2)

### Added
- `accept_evolution(index)` accepts a single rewrite

### Changed
- A stage that fails ends the run with exit code 1 (before: a warning and exit code 0); the results of earlier stages and finished rewrites are saved, and the files of an earlier run stay if there are none
- `--max-sentences` also limits `--offline`; without it, offline rewriting still takes all flagged sentences and the API the first 10
- New tests/test_pipeline.py with stand-in engines; CI runs both test files on Python 3.10 to 3.15 with actions v7, and the whole offline chain with the main branches of the three engines
- README: status block, setup of the engines, render stage and human-review wording match the code
- 24 tests

## 2026.04.2 (2026-04-17)

### Fixed
- CRITICAL: Removed text truncation in `_to_dict()` (was destroying manuscripts on save/load)
- CRITICAL: Filter unknown fields in StyleFlag/EvolvedSentence load (forward-compatible)
- Added `--resume` source file existence check
- Forward `--checkers` arg to checker subprocess
- Added timeout (120s) to `_run_checker` subprocess call

### Added
- Regression tests: full-text roundtrip, unknown-field tolerance
- 10 tests total

## 2026.04.1 (2026-04-17)

### Added
- Initial release: ManuscriptProtocol shared JSON format
- Pipeline orchestrator: check -> evolve -> render
- Threshold gate (blocks render if AI score exceeds limit)
- Offline and API evolution modes
- Markdown report generation
- 8 tests
