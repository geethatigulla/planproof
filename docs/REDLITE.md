# Innodata redlite integration

[Back to README](../README.md)

PlanProof plugs into [redlite](https://github.com/innodatalabs/redlite), Innodata's open-source LLM evaluation harness:
- A task set becomes a redlite `NamedDataset`.
- The deterministic grader becomes a redlite `NamedMetric`.
- Any vision model becomes a `NamedModel`.

redlite messages are text, so the image travels as a reference line that the model wrapper turns back into pixels.

```bash
python -m planproof redlite --out out/run200 --replay gemini-gemini-3.5-flash-lite   # replay cached replies, no key
python -m planproof redlite --out out/run200 --model gemini-3.5-flash-lite --sample 60  # live
python -m planproof redlite --out samples/run --replay gemini-gemini-3.5-flash-lite    # on the committed sample
```

Replaying our cached replies through redlite reproduces the report exactly: 0.661 with the image, 0.168 blind, 0.291 baseline. Runs are stored in redlite's own format under `out/<run>/redlite/`, so they can be browsed in redlite's web viewer (`pip install "redlite[server]"`, then `REDLITE_DATA_DIR=out/run200/redlite python -m redlite server`).

```python
from redlite import run
from planproof.redlite_adapter import planproof_dataset, planproof_metric, gemini_model
run(model=gemini_model("gemini-3.5-flash-lite"), dataset=planproof_dataset("out/run200", sample=60),
    metric=planproof_metric())
```
