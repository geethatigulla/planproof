<p align="center">
  <img src="docs/img/hero.png" alt="PlanProof. Floor plans in, proven answers out. Verified questions for vision AI, and a check that proves a model wrong on plans nobody labelled." width="100%">
</p>

<p align="center">
  <a href="https://github.com/geethatigulla/planproof/actions/workflows/tests.yml"><img src="https://github.com/geethatigulla/planproof/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#task-factory">Task factory</a> ·
  <a href="#proof">Proof</a> ·
  <a href="#label-free-check">Label-free check</a> ·
  <a href="#findings">Findings</a> ·
  <a href="#web-app">Web app</a> ·
  <a href="#docs">Docs</a>
</p>

<img src="docs/img/stats.png" alt="148/148 broken drawings caught. 63.4% right with the picture, 14.7% without. 0/42 compass answers right with the north arrow turned. 23/25 real errors caught with no answer key." width="100%">

**Innodata AI Hackathon, Track 2 (Visual Task Factory).** Image family: architectural floor plans.

<a href="https://github.com/geethatigulla/planproof/releases/tag/demo"><img src="docs/img/video.jpg" alt="Watch the demo: 2 min 42 s, narrated, English" width="100%"></a>

## Quickstart

```bash
git clone https://github.com/geethatigulla/planproof && cd planproof
pip install -r requirements.txt
python -m planproof demo                      # about 30 s, offline, no key
python -m planproof ui                        # web app on 127.0.0.1:8770
python -m planproof check examples/plans      # label-free check of any folder of images (needs GEMINI_API_KEY)
python -m planproof audit                     # recompute every number in this README and docs/
```

No API key? The web app and [`samples/run/dashboard.html`](samples/run/dashboard.html) show real `gemini-3.5-flash-lite` replies.

<a id="architecture"></a>
<img src="docs/img/architecture.png" alt="01 Architecture. One package, three engines: task factory, evaluation and label-free check, on a trust layer of verify, selftest, audit, CI and Docker." width="100%">

One module per step: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#repository-layout).

<a id="task-factory"></a>
<img src="docs/img/factory.png" alt="02 Task factory. Every answer is proven twice: seed, scene graph, renderer, pixel witness; only questions where both agree become tasks." width="100%">

<img src="docs/img/families.jpg" alt="10 question families and 6 difficulty knobs, with the model's accuracy with and without the picture" width="100%">

Balanced answers and minimal-pair twins. Details: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

<a id="proof"></a>
<img src="docs/img/proof.png" alt="03 Proof. 236/236 files rebuilt identically, 148/148 corrupted drawings caught, swapped labels missed (no OCR), 63.4% to 14.7% without the picture, 26.9% by guessing, one changed pixel fails verify, 0.661 in Innodata redlite, claims audit PASS, 446 tests." width="100%">

No task, image or answer was edited by hand; `verify` proves it. Commands and saved logs: [docs/VALIDATION.md](docs/VALIDATION.md), [docs/logs/](docs/logs/).

<a id="label-free-check"></a>
<img src="docs/img/labelfree.png" alt="04 Label-free check. One plan, four answer-preserving copies, the model answers 10, 11, 12 and 10: provably wrong. The true answer is 9." width="100%">

<img src="docs/img/labelfree_shot.jpg" alt="The same real example in the web app: four copies of one plan, three different door counts" width="100%">

```bash
python -m planproof check examples/plans --questions examples/questions.jsonl
```

Method and results: [docs/LABEL_FREE.md](docs/LABEL_FREE.md).

<a id="findings"></a>
<img src="docs/img/findings.png" alt="05 Findings. The model reads the top of the page as north: 0/42 with the north arrow turned, 34/42 once the sheet is turned north-up; 35/44 on north-up plans, 0/44 once turned 90 degrees." width="100%">

864 questions on 236 images; `gemini-3.5-flash-lite`, temperature 0. Every finding: [docs/OVERVIEW.md](docs/OVERVIEW.md#findings).

<a id="web-app"></a>
<img src="docs/img/webapp.jpg" alt="06 Web app. Home, Check and Results views of python -m planproof ui" width="100%">

<img src="docs/img/security.png" alt="Local only: the browser talks to ui.py on 127.0.0.1; API keys stay in the environment and never reach the page" width="100%">

```powershell
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', '<your key>', 'User')   # then: python -m planproof ui
```

<a id="docs"></a>
## Docs

| Page | Contents |
|---|---|
| [docs/OVERVIEW.md](docs/OVERVIEW.md) | the full write-up: problem, method, every check, findings, web app |
| [docs/DESIGN.md](docs/DESIGN.md) | decisions, assumptions, reused parts, models, manual fixes (none) |
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) | generator, pixel witness, gates, question families, knobs, grader |
| [docs/VALIDATION.md](docs/VALIDATION.md) | every check, what each test covers, CI |
| [docs/LABEL_FREE.md](docs/LABEL_FREE.md) | the label-free check and the north-arrow experiment |
| [docs/REDLITE.md](docs/REDLITE.md) | PlanProof inside Innodata's redlite harness |
| [docs/COMMANDS.md](docs/COMMANDS.md) | every command, environment variables, Docker |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | setup, repository layout, samples |
| [docs/diagrams/](docs/diagrams/) | the diagrams as editable `.excalidraw` files and SVG |

## Limits

- Synthetic, rectilinear plans; the label-free check is how PlanProof reaches real ones.
- No OCR: swapped room labels aren't caught.
- One model family, a few hundred questions per run.
- Agreement across copies isn't proof of a right answer; the answer-keyed sets cover that.

## License

MIT. See [LICENSE](LICENSE).
