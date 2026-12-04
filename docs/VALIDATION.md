# Validation: how we know the answers are right

[Back to README](../README.md)

Every check below can be rerun from a fresh clone. `python -m planproof audit` recomputes the numbers on this page and fails if any of them no longer match.

## Checks on the task set

| Check | Result | Command |
|---|---|---|
| **Repeatability.** Rebuild the set from its seed and compare SHA-256 of every image and of `tasks.jsonl`. | 236/236 images and tasks identical: PASS | `python -m planproof verify --out out/run200` |
| **Tamper test.** Edit one pixel of an image or one answer in `tasks.jsonl`. | `verify` fails, because it re-hashes the files on disk before rebuilding | `pytest tests/test_factory.py` |
| **Mutation test.** Corrupt the drawing but keep the old answer key. A good checker must notice. | 100% caught for remove door, add door, move door, shift wall 0.5 m, remove wall (148/148). 40/40 untouched drawings accepted. | `python -m planproof selftest` |
| **Known blind spot.** Swap two room labels. | 0% caught. The pixel witness doesn't read text (no OCR); names are bound by seed points. Stated, not hidden. | same |
| **Rejection funnel.** For 200 accepted plans | 340 candidates drawn; 136 rejected for stretched rooms, 4 for unreachable rooms, 37 questions dropped as ambiguous | `manifest.json` |
| **Shortcut test.** Answer with the most common answer per family, never looking | 26.9%. Early versions scored 40% this way, which exposed biased answers; those were fixed. | `python -m planproof eval --provider prior` |
| **Blind test.** Same questions, picture removed | 14.7%, far below the 63.4% with the picture: the questions need the image | `python -m planproof eval --blind` |
| **Same on every OS.** All outputs are written with LF line endings, so hashes made on Windows match Linux. | tested | `pytest tests/test_factory.py` |
| **Claims audit.** Every number in the README and these docs is recomputed from the saved data | all claims PASS | `python -m planproof audit` |

Without a Gemini key you can run the same checks on the committed sample set:

```bash
python -m planproof verify --out samples/run
python -m planproof audit --out samples/run --meta samples/labelfree_directions --selftest samples/run/selftest.json --quick
```

(The audit on `samples/` reports FAIL for numbers that only hold on the full 200-plan run; the point is that it runs.)

## The test suite

`pytest -q` runs in under a minute and needs no API key. Model calls are replaced by a fake model.

| File | Checks |
|---|---|
| `test_geometry.py` | On 20 seeds: rooms tile the footprint with no overlap, sit on the grid and aren't stretched. Every room is reachable, there is one entrance, and doors sit inside shared walls. Room types are realistic. The printed total is right or clearly wrong. Twins change exactly one thing. |
| `test_witness.py` | Every family on 12 plans has scene graph and pixels agreeing. Only walls are pure black. Direction and largest-room questions are unambiguous. Five kinds of corrupted drawing are caught, and the label-swap blind spot is pinned. |
| `test_grading.py` | Honest replies are read, including abbreviations, number words and direction words. Hedges score nothing: "2 or 3", "N or NE", "yes/no", or naming every room. Partial credit is checked. |
| `test_factory.py` | Schema of every task, unique ids, hashes match files, both witnesses recorded, answers balanced, pinned knobs respected, LF line endings, and tampering detected. |
| `test_metamorphic.py` | The edits are exact (four quarter turns give back the original, borders keep the drawing), the verdict logic is right, and folders of user images and custom question files work. |
| `test_ui.py` | The web UI on a real local server: the page and status never contain the key, task sets and question pages load, files outside the allowed folders and requests from other hosts are refused, bad uploads get a clear message, a check without a key writes the copies, a check with a fake model flags exactly the answers that changed, answers appear while a run is still going, the verify button rebuilds a set, the Home page's numbers come from the saved sets (and refresh when a set changes), and the page loads nothing from other sites. |
| `test_pipeline.py` | Failed API calls are retried and successes cached. Blind mode never sends the image, and the API key is never put in a URL. redlite scores equal ours. The offline demo runs. Every import is in `requirements.txt`, no secrets are in the repo, and the audit catches an edited number. |

CI (`.github/workflows/tests.yml`) runs the suite, the offline demo and `verify --out samples/run` on Ubuntu for every push. A second job builds the Docker image and runs the same three steps inside it.

Saved outputs of these checks are in [logs/](logs/): `audit.txt` (full audit, 25/25 claims), `pytest.txt` (446 passed) and `demo_fresh_clone.txt` (the offline demo in a fresh copy with no API key). No task, image or answer was edited by hand; see [DESIGN.md](DESIGN.md#manual-fixes).
