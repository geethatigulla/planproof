# Commands

[Back to README](../README.md)

Run each as `python -m planproof <command>`, or as `planproof <command>` after `pip install -e .`. Add `--help` to any command for all options.

| Command | Does |
|---|---|
| `generate --n 200 --seed 7 --out out/run200` | build a task set (`--fix n_rooms=9 show_dims=false` pins knobs) |
| `verify --out out/run200` | check the files on disk match the manifest, rebuild, compare every hash |
| `selftest --n 40` | mutation-test the pixel witness |
| `eval --model gemini-3.5-flash-lite --sample 300 [--blind]` | evaluate a model (cached, resumable, rate-limited) |
| `eval --provider openai --model ... --base-url ...` | any OpenAI-compatible vision endpoint |
| `eval --provider prior` | most-common-answer baseline, no key |
| `meta --images DIR` / `meta --from-run RUN` | label-free task set: each question on edited copies |
| `check DIR` | label-free check of your own images in one step |
| `report --out RUN` | write `report.md` and `results.json` |
| `dashboard --out RUN [--include out/meta_dir]` | write `dashboard.html` |
| `redlite ...` | evaluate through Innodata redlite ([REDLITE.md](REDLITE.md)) |
| `ui [--port 8770]` | local web app on 127.0.0.1: run checks, browse results, verify sets ([LABEL_FREE.md](LABEL_FREE.md#in-the-browser)) |
| `audit` | recompute every number in the README and docs and check it is stated there |
| `demo` | everything above, offline, in about a minute |

## Environment variables

| Variable | Used by |
|---|---|
| `GEMINI_API_KEY` | `--provider gemini` (default) |
| `OPENAI_API_KEY` | `--provider openai` |
| `REDLITE_DATA_DIR` | where redlite stores runs (default `<run>/redlite`) |

Keys are read from the environment only. They are never written to disk or put in a URL (a test checks this).

## Model runs

- Replies are cached in `evals/<provider>-<model>/responses.jsonl`. Rerunning skips questions already answered, so a run stopped by a quota limit carries on where it stopped.
- `--rpm` limits requests per minute and `--workers` sets parallel requests. Failed calls are retried with backoff.
- `--sample N` picks N questions, an equal share per family, with twin pairs kept together. The pick is by hash of the question id, so it is the same every time and the same for every model.
- Temperature is 0.

## Docker

```bash
docker build -t planproof .
docker run --rm -v "$PWD/out:/app/out" planproof                                   # offline demo
docker run --rm -e GEMINI_API_KEY -v "$PWD/out:/app/out" planproof                 # plus Gemini sample
docker run --rm -e GEMINI_API_KEY -v "$PWD/my_plans:/data" -v "$PWD/out:/app/out" planproof \
    python -m planproof check /data --out /app/out/check                          # your own images
```

The web UI listens on 127.0.0.1 only, so run it on your machine rather than in the container. CI builds this image on every push and runs the offline demo, the test suite and `verify --out samples/run` inside it (the `docker` job in `.github/workflows/tests.yml`).
