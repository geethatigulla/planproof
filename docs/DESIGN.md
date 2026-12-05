# Design notes: decisions, assumptions, reused parts, models

[Back to README](../README.md)

This page is the technical explanation the hackathon asks for: why PlanProof is built the way it is, what it assumes, what it reuses, which models it uses and why, and how tasks are varied. The mechanics are in [HOW_IT_WORKS.md](HOW_IT_WORKS.md) and the evidence in [VALIDATION.md](VALIDATION.md).

## Design decisions

| Decision | Why |
|---|---|
| **Draw our own plans from a scene graph** instead of labelling real ones | Every fact (rooms, doors, areas, directions) is known before the image exists, so answers need no human labeller and every knob can be changed one at a time. |
| **Two independent witnesses** (scene graph and pixels) must agree | A renderer bug or a hidden wall would make the scene-graph answer wrong for the picture. The pixel witness reads only black pixels, so it catches those cases. The mutation test shows it does (148/148). |
| **A strict drawing contract**: walls are the only pure-black pixels, at a fixed thickness and scale | It makes the pixel witness simple enough to trust and test, without OCR or a learned model. |
| **Throw out ambiguous questions** (near-tie areas, directions near a sector boundary) | A question with two defensible answers measures nothing. |
| **Balanced answers and minimal-pair twins** | Guessing the common answer scores only 26.9%, and twins show whether the model notices one change. |
| **Seeded, hashed, rebuildable outputs** | `verify` rebuilds any set from its seed and compares SHA-256 of every file, so judges can confirm the samples are what the code makes. |
| **A label-free check for images we did not draw** | Real plans have no answer key. Edits that cannot change the true answer (turn the whole sheet, add a border, JPEG) turn a changed answer into proof of error. |
| **Python standard library for the web app** | No framework to install or secure; the server listens on 127.0.0.1 only. |
| **A claims audit** | Every number in the README and docs is recomputed from saved data, so the write-up cannot drift from the results. |

## Core assumptions

- Plans are rectilinear, on a 0.5 m grid, with 3–10 rooms, no furniture, stairs or curved walls. Real CAD exports are messier; the label-free check is how PlanProof reaches them.
- Room names are bound to rooms by the generator, not read from pixels (no OCR). The label-swap mutation shows this blind spot openly (0/40 caught).
- The north-arrow angle and the printed area total are taken from the generator, since both are drawn from those same values.
- Areas are measured to wall centre-lines, and graded with ±5% full and ±10% half credit.
- The label-free edits keep the true answer: when the whole sheet turns, the north arrow turns with it, so compass answers are unchanged. A border, a 75% shrink or JPEG quality 30 adds or removes no walls, doors or text.
- Agreement across copies is not proof of a right answer. A model that is wrong the same way on every copy is not caught by the label-free check; the answer-keyed sets and the no-image baseline cover that case.

## Reused components

| Component | Used for |
|---|---|
| Python standard library | the web app server (`http.server`), JSON, hashing, threads |
| NumPy | image arrays, noise for the damage knob |
| Pillow | drawing the plans, image edits, JPEG |
| SciPy (`ndimage`) | region labelling and morphology in the pixel witness |
| requests | calls to the Gemini and OpenAI-compatible APIs |
| [redlite](https://github.com/innodatalabs/redlite) (Innodata) | an independent run of our scores through Innodata's evaluation harness ([REDLITE.md](REDLITE.md)) |
| pytest | the test suite |

Everything else (generator, renderer, pixel witness, gates, grader, label-free check, reports, dashboard, web app) is written for this project.

## Model choices

- **`gemini-3.5-flash-lite`**, temperature 0, one reply per question. It reads images and its free tier allows enough calls for a few hundred questions. The larger `gemini-3.5-flash` got almost no free-tier quota, so it is not reported.
- **No-image run** of the same model (`--blind`): the same questions without the picture, to show the questions need the image.
- **Most-common-answer baseline** (`--provider prior`): no model at all, to show balanced answers keep guessing low.
- **Any OpenAI-compatible endpoint** can be evaluated with `--provider openai --base-url ...`. Replies are cached, so runs resume after a quota stop.

## Task variation strategy

- **10 question families across 7 skills** (counting, topology, measurement, comparison, spatial, reading, audit), with 4 questions per plan picked to spread families evenly.
- **6 difficulty knobs** sampled per plan and recorded per task: room count, printed sizes, abbreviated labels, north-arrow angle, image damage, extra doors. Any knob can be pinned (`--fix`) to test one cause at a time.
- **Minimal-pair twins** for a quarter of plans: one door added or the printed total flipped, so the right answer changes and nothing else does.
- **Label-free copies** of any question: turned 90°/180°/270°, white border, shrunk, JPEG, and a north-up experiment for direction questions.

## Manual fixes

None to outputs. No task, image or answer in `out/` or `samples/` was edited by hand: every file is written by the pipeline, and `verify` proves it by rebuilding each set from its seed and matching every hash. Problems found by our own checks were fixed in the code and the sets rebuilt. For example, the shortcut test once scored 40% by always giving the most common answer, which exposed unbalanced answers; the generator now balances them.

## Tools and models used to build it

- The code, tests and docs were written with **Claude Code** (Anthropic) as the coding assistant, directed and reviewed by the author.
- **`gemini-3.5-flash-lite`** (Google) is the model under test.
- The demo video: narration from a Microsoft neural text-to-speech voice (en-IN, via the open-source `edge-tts`), sound effects generated with Stable Audio, background music and pixel art made in code for this video. The web app footage is a screen recording of `python -m planproof ui`.
- The README graphics: diagrams drawn as Excalidraw scenes (editable sources in [diagrams/](diagrams/)), panels laid out in HTML with the Inter, Instrument Serif and JetBrains Mono fonts, and screenshots of `python -m planproof ui`.
