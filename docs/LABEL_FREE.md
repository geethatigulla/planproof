# The label-free check

[Back to README](../README.md)

## Idea

Some edits to a drawing can't change the answer to a question about it:

| Edit | Name | Why the answer stays the same |
|---|---|---|
| Turn the whole sheet by 90°, 180° or 270° | `rot90`, `rot180`, `rot270` | The north arrow turns with it, so directions, counts, areas and doors all stay the same. |
| Add a white border | `pad` | Nothing in the drawing moves. |
| Shrink the image | `shrink` | Same drawing, fewer pixels. |
| Save as a low-quality JPEG | `jpeg` | Same drawing, compression noise. |
| Turn the sheet so the arrow points up | `north_up` | Used only for the cause experiment below. |

PlanProof asks the same question about the original and each edited copy. If the answers differ, the model is provably wrong at least once, and no answer key is needed. This is metamorphic testing applied to visual questions.

## In the browser

```bash
python -m planproof ui
```

This opens a local page (http://127.0.0.1:8770) with three views:

- **Home.** A guided tour: how the factory and the two witnesses work, the question families and knobs, every validation check, the north-arrow finding, the label-free check with real examples, a guide to the other two views, the security rules and the commands. Every number is read from the saved sets through `/api/overview` (the full runs in `out/` when present, else the copies in `samples/`), so it matches `audit`.
- **Check.** Add floor plan images (or click *Use the example plans*), tick the questions, add your own, choose the edits and the model. The page shows how many model calls that will take before you start. Results appear as the model answers: one row per question and image, marked *consistent*, *provably wrong* or *unreadable*, with the answer for each edited copy. Answers that differ from the original are shown in red; open a row to see every copy and its answer.
- **Results.** Every task set in `samples/` and `out/`, including the checks run in the UI. Answer-keyed sets show accuracy per model and family and every question with the model's reply (filter by family, or show only wrong answers). Label-free sets show the same rows as *Check*. *Verify repeatability* runs `verify`, which rebuilds the set from its seed and compares every hash.

Each check is saved as an ordinary task set in `out/ui/`, so `verify`, `report` and `dashboard` work on it too. The server listens on 127.0.0.1 only, refuses requests from other sites, and serves files only from `samples/`, `out/` and `examples/`. API keys stay in environment variables: the page is told whether a key exists, never the key itself. Without a key you can still browse everything and make the edited copies.

## Check your own images from the command line

```bash
python -m planproof check examples/plans --model gemini-3.5-flash-lite                                   # any folder of images
python -m planproof check examples/plans --questions examples/questions.jsonl --model gemini-3.5-flash-lite  # your own questions
python -m planproof check my_plans/ --provider openai --model <model> --base-url <url>                     # any OpenAI-compatible endpoint
```

The key is read from `GEMINI_API_KEY` (or `OPENAI_API_KEY`). Without a key, `check` only writes the task set, so you can inspect it or run another model on it later with `eval`.

`check` asks three questions by default, which work on any floor plan with a north arrow:
- How many rooms are there?
- How many doors are there?
- Which way does the entrance face?

A questions file adds your own: one JSON object per line. See [examples/questions.jsonl](../examples/questions.jsonl).

```json
{"key": "bedrooms", "question": "How many bedrooms are in this floor plan?", "answer_type": "int"}
{"key": "has_store", "question": "Is there a store room in this floor plan? Answer yes or no.", "answer_type": "yesno"}
```

| Field | Required | Values |
|---|---|---|
| `question` | yes | the text sent to the model |
| `answer_type` | yes | `int`, `number`, `direction`, `yesno`, `choice`, `set` |
| `key` | no | short name used in reports |
| `choices` | no | allowed answers for `choice` and `set`; without them, replies are compared as normalised text |
| `answer` | no | if you know it, accuracy is reported too |

Output: the task set, the model's replies, every provably wrong case printed in the terminal, and a `dashboard.html` showing each pair of images that got different answers.

## Does it find real errors?

On PlanProof's own plans the true answer is known, so we can measure how much real error the label-free check finds. For exact answers (counts, names, directions) a flag can never be a false alarm, because two different answers can't both be right. For areas it can, and those are counted.

### Directions

Set `out/meta_dir`: all 87 direction questions in `out/run200`, each asked as drawn, turned 90°, 180° and 270°, and (when the arrow is turned) turned north-up. Model: `gemini-3.5-flash-lite`, 390 answers.

| | Right |
|---|---|
| Arrow turned, sheet as drawn | 0/42 |
| Same plans, sheet turned so north points up | 34/42 |
| Plans drawn north-up, as drawn | 35/44 |
| Same plans, sheet turned 90° | 0/44 |

- Without any answer key, the check flags 86/86 judged questions as provably wrong (1 reply couldn't be parsed).
- Checked against the key, it caught 86/86 real errors, with 0 false alarm.
- In 41 of 86 questions the answer turns exactly with the page.

The model isn't bad at directions; it reads "up" as north. Turning the page fixes it or breaks it every time.

### Other question types

Set `out/meta_mix`: 45 questions from the other nine families (5 each), each asked as drawn, turned 90°, with a white border and as JPEG. Model: `gemini-3.5-flash-lite`, 180 answers.

| Version | Right | Answer changed from the original |
|---|---|---|
| As drawn | 30/45 | |
| Turned 90° | 30/45 | 14/45 |
| White border | 29/45 | 9/45 |
| JPEG | 33/45 | 11/45 |

- Without any answer key, the check flags 23/45 questions as provably wrong.
- Checked against the key, the model was wrong on at least one version of 25 questions. The check caught 23/25 of them, with 0 false alarm. The 2 it missed were wrong the same way on every copy.
- Accuracy barely moves between versions, yet the answers move a lot: a white border, which changes nothing in the drawing, changes the answer to 9 of 45 questions. No single edit is the problem; the model's answers to these questions are unstable, and any edit exposes that.
- Flagged most often: areas and the area audit (4/5 each); never: door paths (0/5).

## Build a label-free set from a task set

```bash
python -m planproof meta --from-run out/run200 --families direction --transforms rot90 rot180 rot270 --out out/meta_dir
python -m planproof meta --images my_plans/ --questions my_questions.jsonl --out out/my_meta
python -m planproof eval --out out/meta_dir --model gemini-3.5-flash-lite
python -m planproof dashboard --out out/run200 --include out/meta_dir
```

Label-free sets have their own `manifest.json` with hashes, so `verify` works on them too.

## Limits

The label-free check proves a model wrong only when its answers disagree. A model that is wrong *in the same way* on every copy, or that ignores the image entirely, is not caught. The no-image baseline and the answer-keyed sets cover that case.
