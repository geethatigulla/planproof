# Development

[Back to README](../README.md)

## Setup

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows; on Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .                  # optional: adds the `planproof` command
pytest -q
```

Python 3.11 or newer. `requirements.txt` pins the exact versions we tested with; `pyproject.toml` gives the looser ranges used by `pip install .`.

## Repository layout

```
planproof/              the package
  cli.py                every command
  geometry.py           scene graph generator, twins
  render.py             drawing contract, degradation
  witness.py            pixel witness (no scene graph access)
  questions.py          10 question families, ambiguity guards
  factory.py            gates, difficulty, manifest, hashes
  selftest.py           mutation testing of the witness
  grading.py            deterministic grader with partial credit
  models.py             Gemini / OpenAI-compatible / baseline clients
  evaluate.py           cached, resumable, stratified evaluation
  metamorphic.py        label-free check: answer-preserving edits, verdicts
  report.py             findings tables
  dashboard.py          self-contained HTML results page
  audit.py              recompute the numbers in README and docs/
  ui.py                 local web app (standard library HTTP server)
  static/ui.html        the web app's single page (Home, Check, Results)
  redlite_adapter.py    Innodata redlite integration
tests/                  pytest suite, no API key needed
docs/                   these pages
examples/               3 plan images and a custom questions file, for `check`
samples/                committed outputs with real Gemini replies (about 18 MB)
  run/                  20 plans, 86 questions, selftest, report, dashboard
  labelfree_directions/ direction questions on turned copies
  labelfree_other/      the other nine families on turned, padded and JPEG copies
scripts/make_samples.py rebuilds samples/ and examples/plans
scripts/build_site.py   builds the read-only online copy of the web app (GitHub Pages)
.github/workflows/      CI: tests, offline demo, verify samples
Dockerfile              offline demo in a container
```

`out/` holds the full runs (`out/run200`, `out/meta_dir`, `out/meta_mix`). It is not committed because it is large; every set in it is rebuilt byte for byte from its seed with `generate` or `meta`, and `verify` proves it.

## Samples

`samples/run` is the same as the first 20 plans of `out/run200` (same seed, byte-identical questions), so the Gemini replies collected on the full run are copied in. To rebuild after a change:

```bash
python scripts/make_samples.py
python -m planproof verify --out samples/run
```

Replies collected directly on a sample set are kept across rebuilds.

## Before committing

```bash
pytest -q
python -m planproof audit          # needs out/run200 and the meta sets; about 3 minutes
```

If a change moves a number, the audit names the claim and the text it expected; update the README or the docs page.

## Conventions

- All files PlanProof writes use LF line endings (`newline="\n"`), so hashes are the same on every OS. `.gitattributes` keeps the repo LF too.
- Keys come from environment variables only. `tests/test_pipeline.py` scans the repo for anything that looks like a key.
- Every new import goes in `requirements.txt` and `pyproject.toml`; a test checks this.
- Model calls in tests use the fake model with `rpm=0`, so the suite never touches the network.
