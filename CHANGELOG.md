# Changelog

## Unreleased (2026-12-25)

### Fixed
- Default `--model` `claude-sonnet-4-20250514` (retired 15 June 2026) replaced by `claude-sonnet-5-6`
- Auto-discovery now finds publishing_engine (it has `engine/render_paper.py`, no `cli.py`)
- A relative manuscript path is made absolute before the engines run in their own folders
- A repeated check (e.g. after `--resume`) replaces the old flags instead of doubling them

### Changed
- New tests/test_pipeline.py with stand-in engines; CI runs both test files on Python 3.11 to 3.14 with actions v7
- README: status block, render stage and human-review wording match the code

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
