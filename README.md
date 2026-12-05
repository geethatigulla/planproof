# PlanProof

[![tests](https://github.com/geethatigulla/planproof/actions/workflows/tests.yml/badge.svg)](https://github.com/geethatigulla/planproof/actions/workflows/tests.yml)

**Verified floor plan questions for vision AI, plus a label-free check that proves a model wrong on images nobody has labelled, including yours.**

Innodata AI Hackathon 2026, Track 2 (Visual Task Factory). Image family: architectural floor plans.

<p align="center">
  <img src="docs/img/home.jpg" alt="The PlanProof web app home page: one plan in five copies, the model's answer changes between copies, stamped provably wrong" width="100%">
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#proof-the-answers-are-right">Proof</a> ·
  <a href="#the-label-free-check">Label-free check</a> ·
  <a href="#findings">Findings</a> ·
  <a href="#web-app">Web app</a> ·
  <a href="#documentation">Docs</a>
</p>

## Quickstart

```bash
git clone https://github.com/geethatigulla/planproof && cd planproof
pip install -r requirements.txt
python -m planproof demo                      # about 30 s, offline, no key
python -m planproof ui                        # web app on 127.0.0.1:8770: tour, check your own images, every result
python -m planproof check examples/plans      # label-free check of any folder of images (needs GEMINI_API_KEY)
python -m planproof audit                     # recompute every number in this README and docs/
```

No API key? `python -m planproof ui` still works: everything except running a model. Or open [`samples/run/dashboard.html`](samples/run/dashboard.html): it shows a 20-plan set with real `gemini-3.5-flash-lite` replies, both label-free sections and real mistakes. `python -m planproof verify --out samples/run` proves the set rebuilds byte for byte.

## What is different

Most visual task factories can only test pictures they drew themselves, because the answer is known only for those. PlanProof does three things:

1. **Proven answers on its own plans.** Every answer is computed twice, from the scene graph and again from the pixels, and kept only if both agree.
2. **Proof of error on any image, without labels.** Turning the whole sheet, adding a border or saving as JPEG cannot change the true answer. If a model's answer changes, it is provably wrong at least once. `planproof check` does this on any folder of images, including real plans.
3. **Why it fails, not just how often.** A controlled experiment turns the sheet so the north arrow points up. Accuracy jumps from 0 to 81%, which shows the model reads page orientation and ignores the arrow.

**Headline finding.** `gemini-3.5-flash-lite` answers compass questions as if the top of the page were north:
- With the north arrow turned, it got **0/42** right.
- With the same plans and questions, and the sheet turned so north points up, it got **34/42** right.
- On plans drawn north-up, it got 35/44 right, and **0/44** once the sheet was turned 90°.

Apps that run Vastu checks on an uploaded floor plan depend on exactly this skill. They read room directions from the north arrow, and some say they run on Gemini.

## The problem

Construction and property software now asks AI models to read floor plans: count rooms, check areas, follow doors and plan routes. Companies such as Bild AI, InspectMind and Manycore are building products on exactly this. In India, consumer apps already run Vastu checks, room by room, on an uploaded plan. A wrong area, a missed door or a wrong direction costs real money.

To trust these models you need test questions whose answers are known to be right. Hand-labelled plans are slow, expensive and sometimes wrong, and real plans can't be varied one knob at a time. PlanProof generates its own plans, so every fact is known before the image exists, and checks every answer again from the pixels. For images it didn't draw, it uses edits that cannot change the true answer, so a model can be caught being wrong even when nobody knows the right answer.

## Architecture

![PlanProof architecture: CLI and web app on top of three engines (task factory, evaluation, label-free check) and a trust layer (verify, selftest, audit, CI)](docs/diagrams/architecture.svg)

One Python package, one module per step. The **task factory** makes plans and questions whose answers are proven. **Evaluation** asks a model, grades each reply by rules against the proven answer and writes reports. The **label-free check** works on any image, with no answer key. Under all three, a **trust layer** lets anyone re-check every claim: `verify`, `selftest`, `audit`, the test suite and CI. Module by module: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#repository-layout).

## How it works

![Task factory workflow: seed, scene graph, renderer, pixel witness; only questions where both agree become tasks, which then pass ambiguity guards, balancing and twins](docs/diagrams/factory.svg)

- **10 question families, 7 skills:** counting rooms and doors, door paths, connected rooms, areas, largest room, compass directions, entrance room, and checking a printed total.
- **6 difficulty knobs**, each recorded per task and pinnable: room count, printed sizes, abbreviated labels, north-arrow angle, image damage, extra doors.
- **Minimal-pair twins:** a quarter of the plans get a copy with one door added or the printed total flipped, so the right answer changes and nothing else does.
- **Balanced answers**, so guessing the common answer doesn't pay.

![The 10 question families in the web app, each with the model's accuracy with and without the picture](docs/img/families.jpg)

Details: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

## Proof the answers are right

| Check | Result |
|---|---|
| Repeatability: rebuild from the seed, compare SHA-256 of every file | 236/236 images and tasks identical |
| Mutation test: corrupt the drawing, keep the old answer key | every corruption caught (148/148); 40/40 untouched drawings accepted |
| Shortcut test: always give the most common answer | 26.9% |
| Tamper test: edit one pixel or one answer | `verify` fails |
| Test suite | 446 tests pass |
| Claims audit | every number in this README and in `docs/` recomputed from saved data: PASS |
| Saved logs | the full audit, the test run and a demo in a fresh clone: [docs/logs/](docs/logs/) |

Known blind spot, stated rather than hidden: the pixel witness doesn't read text, so swapping two room labels isn't caught. No task, image or answer was edited by hand; `verify` proves it. Details and commands: [docs/VALIDATION.md](docs/VALIDATION.md).

![Every validation check in the web app: repeatability, mutation test, the stated blind spot, no-picture run, shortcut baseline, tamper test, redlite, claims audit, test suite](docs/img/proof.jpg)

## The label-free check

![Label-free check workflow: one plan and question, answer-preserving copies, the model's answers, and the verdict](docs/diagrams/labelfree.svg)

Real plans have no answer key, but some edits cannot change the true answer. If the model answers differently on two copies of the same plan, at least one answer is wrong, and the check knows it without a label. Agreement is not proof of a right answer: the answer-keyed sets and the no-image run cover that case.

![A real example in the web app: the same door-count question on four copies of one plan gets three different answers](docs/img/labelfree.jpg)

Run it on any folder of images with `python -m planproof check` ([below](#check-your-own-floor-plans-from-the-command-line)) or in the web app's **Check** view. Method and results: [docs/LABEL_FREE.md](docs/LABEL_FREE.md).

## Findings

Task set `out/run200`: 864 questions on 236 images, seed 7. Model: `gemini-3.5-flash-lite`, temperature 0, 317 questions stratified by family. The larger `gemini-3.5-flash` gets almost no free-tier quota, so it is not reported. Any model can be added with `eval`, and runs resume from cache.

| | Accuracy |
|---|---|
| With the picture | **63.4%** |
| Same questions, picture removed | 14.7% (272 answered) |
| Always the most common answer | 26.9% |

1. **The model reads the drawing.** Removing the picture cuts accuracy by 35–83 points on most families. The questions can't be answered from text alone.
2. **The north-arrow trap.** Direction questions are 86% right when north points up and 0/16 when the arrow is turned. The model answers as if up were north and ignores the arrow. The label-free check tests the cause on 86 questions ([docs/LABEL_FREE.md](docs/LABEL_FREE.md)).
3. **It reads better than it measures.** Area questions are 95% right when dimensions are printed and 54% when it must use the scale bar.
4. **Counting is the weakest skill.** All doors: 43%. Doors of one room: 50%. Shortest door path: 50%.
5. **Complexity hurts more than image quality.** Accuracy falls from 86% (3–4 rooms) to 50% (9–10 rooms) but stays flat at 61–67% across all four degradation levels.
6. **One change, same answer.** On twin pairs it gets both right only 45% of the time and gives the *same* answer to both 50% of the time, although the correct answers differ.
7. **The label-free check works beyond directions.** On 45 questions from the other nine families, the check flagged 23/45 as provably wrong without an answer key, and caught 23/25 of the real errors with 0 false alarm. Even a plain white border changed 9 of 45 answers ([docs/LABEL_FREE.md](docs/LABEL_FREE.md#other-question-types)).

![The headline finding in the web app: 0/42 with the north arrow turned, 34/42 once the sheet is turned north-up](docs/img/finding.jpg)

Full tables: `out/run200/report.md`. Charts and real mistakes: `out/run200/dashboard.html`. The committed sample set has its own self-contained dashboard, [`samples/run/dashboard.html`](samples/run/dashboard.html):

![The self-contained dashboard of the committed sample set: headline numbers and accuracy per question family with and without the picture](docs/img/dashboard.jpg)

## Web app

```bash
python -m planproof ui                 # opens http://127.0.0.1:8770
python -m planproof ui --port 8771     # another port
```

A local app with three views:

| View | What it does |
|---|---|
| **Home** | A guided tour: how the factory and the two witnesses work, the 10 families and 6 knobs, every validation check, the north-arrow finding and the label-free check, with real model replies. Every number is read from the saved sets, so it matches `audit`. |
| **Check** | Run the label-free check on your own images: drop in up to 12 plans (or use the examples), tick or write questions, pick the edits and the model. The page shows the number of model calls before you start, and each verdict as the answers arrive. Red marks an answer that changed between copies. |
| **Results** | Every task set in `samples/` and `out/`, including checks run in the app: accuracy per model and family, a task browser with each image, question, answer key and reply, the label-free verdicts, and *Verify repeatability*, which rebuilds a set from its seed and compares every hash. |

<table>
  <tr>
    <td width="50%"><b>Check</b>: your images, questions and edits<br><img src="docs/img/check.jpg" alt="Check view: three example plans, three questions and the edits to apply"></td>
    <td width="50%"><b>Results</b>: every task set on disk<br><img src="docs/img/results.jpg" alt="Results view: list of task sets with type, size and model runs"></td>
  </tr>
  <tr>
    <td><b>Label-free verdicts</b>: red marks an answer that changed<br><img src="docs/img/results_check.jpg" alt="Label-free set in Results: 5 of 9 questions provably wrong, answers per copy"></td>
    <td><b>Answer-keyed set</b>: accuracy per model and family<br><img src="docs/img/results_run.jpg" alt="Answer-keyed set in Results: accuracy per model and per family, and the task browser"></td>
  </tr>
  <tr>
    <td><b>One verdict opened</b>: the copies side by side<br><img src="docs/img/results_verdict.jpg" alt="One provably wrong verdict opened: the original, turned, bordered and JPEG copies with the model's answer under each"></td>
    <td><b>Task browser</b>: wrong answers only<br><img src="docs/img/results_tasks.jpg" alt="Task browser filtered to wrong answers: image, question, family, answer key and the model's reply"></td>
  </tr>
</table>

**API key.** Get a Gemini key from [Google AI Studio](https://aistudio.google.com/apikey) and store it as an environment variable, then start (or restart) the app. The header shows whether a key was found.

```powershell
# Windows, saved for your user account (open a new terminal afterwards)
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', '<your key>', 'User')
```
```bash
export GEMINI_API_KEY=...              # macOS / Linux, current shell
```

For any OpenAI-compatible endpoint, set `OPENAI_API_KEY` and pick *OpenAI-compatible* in the app. Without a key, checks still make the edited copies so you can inspect them, and everything else works.

**Security.** The server listens on 127.0.0.1 only and refuses requests from other hosts or sites. Keys stay in the environment: the page is told whether a key exists, never the key. Files are served only from `samples/`, `out/` and `examples/`, and the page loads nothing from other sites. Each rule has a test in `tests/test_ui.py`.

![Web app architecture: the browser talks only to ui.py on 127.0.0.1, which serves files from samples/, out/ and examples/ and runs the pipeline; API keys go from the environment to models.py, never to the page](docs/diagrams/webapp.svg)

## Check your own floor plans from the command line

```bash
export GEMINI_API_KEY=...        # PowerShell: $env:GEMINI_API_KEY = "..."
python -m planproof check examples/plans --questions examples/questions.jsonl
python -m planproof check my_plans/ --provider openai --model <model> --base-url <url>
```

Each question is asked about the original and about turned, padded and JPEG copies. Every case where the answers disagree is printed and shown side by side in `dashboard.html`. Write your own questions as one JSON line each ([examples/questions.jsonl](examples/questions.jsonl)). How it works and how well it finds real errors: [docs/LABEL_FREE.md](docs/LABEL_FREE.md).

## Documentation

| Page | Contents |
|---|---|
| [docs/DESIGN.md](docs/DESIGN.md) | design decisions, assumptions, reused components, model choices, task variation, manual fixes (none), tools used to build it |
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) | generator, drawing contract, pixel witness, gates, question families, knobs, grader, output format |
| [docs/VALIDATION.md](docs/VALIDATION.md) | every check on the task set, what each test file covers, CI |
| [docs/LABEL_FREE.md](docs/LABEL_FREE.md) | the label-free check, the web app, your own images and questions, the north-arrow experiment |
| [docs/REDLITE.md](docs/REDLITE.md) | running PlanProof inside Innodata's redlite harness |
| [docs/COMMANDS.md](docs/COMMANDS.md) | every command, environment variables, Docker |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | setup, repository layout, samples, conventions |
| [docs/diagrams/](docs/diagrams/) | the four diagrams as editable `.excalidraw` files (open them at [excalidraw.com](https://excalidraw.com)) and SVG |

## Repository

```
planproof/   the package (one module per step; see docs/DEVELOPMENT.md), web UI in ui.py + static/
tests/       pytest suite, no API key needed
docs/        documentation; diagrams/ holds the Excalidraw sources, img/ the screenshots
examples/    plan images and a questions file for `check`
samples/     a small committed run with real Gemini replies
scripts/     make_samples.py rebuilds samples/
```

Pinned dependencies are in `requirements.txt` (`requirements-dev.txt` adds pytest). `pip install -e .` adds a `planproof` command. CI runs the tests, the offline demo and `verify` on every push, and builds the Docker image and runs the demo, tests and `verify` inside it.

## Limits

- The plans are synthetic: rectilinear rooms only, with no furniture, stairs or curved walls. They're realistic in structure but cleaner than real CAD exports. The label-free check is how PlanProof reaches real plans.
- Room names aren't verified from pixels (no OCR), as shown by the label-swap mutation.
- Findings come from one model family with samples of a few hundred questions. Per-knob slices are marked with their `n`.
- The label-free check proves a model wrong only when its answers disagree. A model that is wrong *in the same way* on every copy, or that ignores the image entirely, is not caught. The no-image baseline and the answer-keyed sets cover that case.
- Docker is tested in CI only; the authors' machine has no Docker.

## License

MIT. See [LICENSE](LICENSE).
