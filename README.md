# Manuscript Pipeline

> **Status, 25 December 2026:** paused since April 2026. With the three engine repositories side by side, the offline Quick Start (`--check --evolve --offline --render`), `--report`, `--threshold` and `--resume` work today on the publishing_engine sample, and the 24 tests pass. The API mode (default model `claude-sonnet-5-6`) was not run: no live API call was made.
> Checked by an AI agent on Windows with Python 3.10 to 3.15; not checked by a person.

Orchestrator for the five-engine academic manuscript toolkit. Chains detection, evolution, and rendering into a single command with shared protocol.

```
manuscript.qmd
     |
     v
 ┌─────────────────┐     ┌──────────────────┐     ┌───────────────────┐
 │ ai_style_checker │ --> │ sentence_evolver  │ --> │ publishing_engine │
 │  12 checkers     │     │  10 personas      │     │  7 DOCX types     │
 │  score 0-100     │     │  A/B validation   │     │  --validate hook  │
 └─────────────────┘     └──────────────────┘     └───────────────────┘
         |                        |                        |
         v                        v                        v
   AI score + flags        Evolved sentences        Publication DOCX
```

## Quick Start

```bash
# Clone all repos as siblings
git clone https://github.com/ksk5429/manuscript_pipeline
git clone https://github.com/ksk5429/ai_style_checker
git clone https://github.com/ksk5429/sentence_evolver
git clone https://github.com/ksk5429/publishing_engine

pip install -r publishing_engine/requirements.txt   # needed for --render
pip install anthropic                               # needed for --evolve without --offline
cd manuscript_pipeline

# Full pipeline (check + evolve offline + render), e.g. on the sample:
#   python pipeline.py ../publishing_engine/sample/manuscript.qmd --check --evolve --offline --render
python pipeline.py manuscript.qmd --check --evolve --offline --render

# Check only (generates protocol + report)
python pipeline.py manuscript.qmd --check --report report.md

# Check with threshold gate (exit code 1 and no render if AI score > 30)
python pipeline.py manuscript.qmd --check --render --threshold 30

# Check + evolve with Claude API (10 writer personas)
export ANTHROPIC_API_KEY=sk-ant-...
python pipeline.py manuscript.qmd --check --evolve

# Resume from saved protocol
python pipeline.py --resume manuscript_protocol.json --evolve --render

# Specify engine paths explicitly
python pipeline.py manuscript.qmd --check --evolve \
    --checker-path /path/to/ai_style_checker \
    --evolver-path /path/to/sentence_evolver \
    --engine-path  /path/to/publishing_engine
```

A stage that fails ends the run with exit code 1. The results of the stages before it stay in the protocol file, and so do the rewrites that were finished when the API stopped answering. If the first stage fails, the files of an earlier run are not touched. A run that works replaces `manuscript_protocol.json`, with the rewrites in it: use `--resume` or `-o` to keep an earlier one.

The engines are searched beside this folder, inside it, in your home folder, and in the folder named by the variable `ENGINES_DIR`. `pip install .` adds the command `manuscript-pipeline`; it then needs `ENGINES_DIR` or the three path options.

## The Protocol

All engines communicate through `ManuscriptProtocol` -- a shared JSON envelope:

```json
{
  "source_path": "manuscript.qmd",
  "ai_score": 20.6,
  "ai_label": "Mostly human, minor AI patterns",
  "style_flags": [...],
  "evolved_sentences": [...],
  "render_outputs": [...],
  "stages_completed": ["check", "evolve", "render"]
}
```

Features:
- **Resume from any stage** -- save protocol, review, continue later
- **Human review between stages** -- evolved sentences are stored in the protocol and the `--report` for a person to review. Nothing applies them to the manuscript: the render stage renders the `.qmd` as it stands, so accepted rewrites must be copied into it by hand
- **Forward-compatible** -- unknown fields in JSON are gracefully ignored
- **Full text preserved** -- no truncation in save/load roundtrip

To use a rewrite, copy it into the manuscript, or let Python apply the ones you accept:

```python
from protocol import ManuscriptProtocol

proto = ManuscriptProtocol.load("manuscript_protocol.json")
for i, s in enumerate(proto.evolved_sentences):
    print(i, s.original, "->", s.evolved)
proto.accept_evolution(0)          # or proto.accept_all_evolutions()
print(proto.get_evolved_text())    # the text without its YAML header
```

## Pipeline Stages

### Stage 1: Check (`--check`)
Runs [ai_style_checker](https://github.com/ksk5429/ai_style_checker) with 12 checkers. Produces AI likelihood score (0-100), flags issues by severity, and forwards `--checkers` filter to the subprocess.

### Stage 2: Evolve (`--evolve`)
Runs [sentence_evolver](https://github.com/ksk5429/sentence_evolver) on flagged sentences (WARNING+ severity). Two modes:
- `--offline`: Rule-based transforms (no API, instant, free), on all flagged sentences
- Default: Claude API with 10 writer personas + Delphi consensus + A/B validation (`--model`, default `claude-sonnet-5-6`), on the first 10 flagged sentences (up to 21 API calls each)

`--max-sentences` changes the number.

### Stage 3: Render (`--render`)
Runs [publishing_engine](https://github.com/ksk5429/publishing_engine)'s `render_paper.py` on the folder of the `.qmd`, which must be called `manuscript.qmd`: the full manuscript, the text-only manuscript and, when the folder has a `revision_marks.py`, the revised manuscript. The four companion documents (figures and tables, response to reviewers, supplementary material, cover letter) come from publishing_engine's own scripts. The stage lists the `.docx` files that it wrote to the folder's `_output/`.

## Pre-render Validation Hook

The publishing_engine has built-in ai_style_checker integration:

```bash
# In publishing_engine directory
python engine/render_paper.py sample --validate
python engine/render_paper.py sample --validate --threshold 30
python engine/render_paper.py --all --validate --threshold 30
```

## Architecture

```
manuscript_pipeline/
├── pipeline.py         # CLI orchestrator (3-stage subprocess chaining)
├── protocol.py         # ManuscriptProtocol (shared JSON format)
├── tests/
│   ├── test_protocol.py  # 14 tests (roundtrip, unknown fields, repeated check, etc.)
│   └── test_pipeline.py  # 10 tests with stand-in engines (paths, resume, threshold, failed stages, etc.)
└── pyproject.toml
```

## Ecosystem

| Repo | Purpose | Standalone? |
|------|---------|-------------|
| [ai_style_checker](https://github.com/ksk5429/ai_style_checker) | 12-checker AI detection + fingerprinting | Yes |
| [sentence_evolver](https://github.com/ksk5429/sentence_evolver) | 10-persona sentence rewriting + A/B scoring | Yes |
| [publishing_engine](https://github.com/ksk5429/publishing_engine) | .qmd to 7 DOCX types + validation hook | Yes |
| **manuscript_pipeline** | Orchestrator (this repo) | Needs the others |
| [pdf_search_engine](https://github.com/ksk5429/pdf_search_engine) | Academic PDF discovery + markdown conversion | Yes |

## License

Apache 2.0
