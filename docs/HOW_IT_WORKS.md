# How PlanProof works

[Back to README](../README.md)

PlanProof draws its own floor plans, so every fact about a plan is known before the image exists. Every answer is then worked out a second time from the pixels alone, and a question is kept only if the two answers agree.

```
seed ──► scene graph ──► renderer ──► PNG ──► pixel witness ──► agree? ──► task
         (rooms, doors,                      (re-derives rooms,     │
          windows, areas)                     doors, areas from     └─ no ► rejected
                                              black pixels only)
```

## Pipeline

| Step | What happens | Code |
|---|---|---|
| Generate | Binary space partition on a 0.5 m grid gives 3–10 rectilinear rooms. Rooms get realistic types: the Living Room is one of the three largest, bathrooms and stores are among the smaller half. Doors form a random spanning tree from the Living Room plus 0–2 extra doors. The entrance sits on an exterior wall of a living, dining or kitchen room. | `geometry.py` |
| Render | A fixed drawing contract: walls are the *only* pure-black pixels, 10 px thick at 50 px/m. The drawing adds door arcs, windows, labels (optionally abbreviated), optional dimensions, a rotated north arrow, a 4 m scale bar and a printed area total. The printed total is right only half the time. | `render.py` |
| Witness 1 | Answers computed from the scene graph. | `questions.py` |
| Witness 2 | Answers re-derived from pixels only. Black pixels become a wall mask. Door gaps are closed with 64 px line kernels, and the pixels this adds are door candidates. Free space is labelled into regions, and a door is a candidate touching exactly two regions. Centre-line area is computed as `A = A_in + P_in·t/2 + 4(t/2)²`. | `witness.py` |
| Gate | A plan is kept only if both witnesses agree on room count, every door and every area (within 2%). Every question's two answers must also agree. Ambiguous questions are dropped: the largest room must beat the runner-up by 12%, and a direction must be at least 12° from a sector boundary. Plans with stretched rooms (aspect ratio over 3.2) or unreachable rooms are rejected. | `factory.py` |
| Degrade | The model sees a copy that may be rotated, blurred, noisy and JPEG-compressed, at 4 levels. The witness always checks the clean copy. | `render.py` |
| Twins | 25% of plans get a minimal-pair twin: identical except one door added, or the printed total flipped between right and wrong. The correct answer changes and nothing else does. | `geometry.py` |

Witness 2 takes two values from the generator rather than reading them from pixels: the north-arrow angle and the printed total. Both are drawn from those same values, and the questions that use them are graded against the generator's numbers.

## Question families (10 families, 7 skills)

| Family | Skill | Example | Answer |
|---|---|---|---|
| room_count | counting | How many rooms are in this floor plan? | int |
| total_doors | counting | How many doors in total, including the main entrance? | int |
| doors_of_room | counting | How many doors open into Bedroom 1? | int |
| connected_rooms | topology | Which rooms can you walk into directly from the Kitchen? | set |
| door_path | topology | Fewest doors to walk from the entrance to Bedroom 2? | int |
| room_area | measurement | Area of Bedroom 2 in m², to wall centre-lines? | number (±5% full, ±10% half credit) |
| extreme_room | comparison | Which room has the largest floor area? | choice |
| direction | spatial | Using the north arrow, which direction is the Kitchen from the Bedroom? | one of 8 |
| entrance_room | reading | Which room does the main entrance open into? | choice |
| area_audit | audit | Is the printed total within 5% of the true sum? | yes/no |

Answer values are balanced on purpose. Rooms are chosen so that, for example, door counts of 1, 2 and 3 appear equally often, and the printed total is wrong half the time. A model can't score well by learning the common answer.

## Difficulty knobs

Every task records the knobs used to draw it. Each knob can be pinned, for example `--fix n_rooms=9 show_dims=false`:

| Knob | Values | Effect |
|---|---|---|
| `n_rooms` | 3–10 | more rooms, doors and labels |
| `show_dims` | on / off | sizes printed, or measure with the scale bar |
| `abbrev` | on / off | "BR2", "KIT" instead of full names |
| `compass_rot` | 0 / 90 / 180 / 270 | north arrow no longer points up |
| `degrade` | 0–3 | rotation, blur, noise, JPEG |
| `extra_doors` | 0–2 | loops in the door graph |

Difficulty score = family base + knob penalties, giving tiers easy / medium / hard.

## Grading

`grading.py` is deterministic: the same reply always gets the same score.

- Honest replies are read, including abbreviations ("BR2"), number words ("three") and direction words ("north-west").
- Hedges score nothing: "2 or 3", "N or NE", "yes/no", or naming every room.
- Room numbers aren't mistaken for answers: "Bedroom 2 has 3 doors" reads as 3.
- Areas get full credit within ±5% and half credit within ±10%.
- Questions without an answer key (your own images) are parsed but not scored.

## Output format

`tasks.jsonl` has one task per line:

```json
{"id": "fp00000_q0", "plan_id": "fp00000", "image": "images/fp00000.png",
 "question": "How many doors open into the Bedroom 1? ...", "answer_format": "Reply with a single whole number only.",
 "answer": 2, "answer_type": "int", "tolerance": 0.0, "family": "doors_of_room", "skill": "counting",
 "difficulty": 2.5, "tier": "medium",
 "knobs": {"n_rooms": 7, "show_dims": false, "abbrev": false, "compass_rot": 180, "degrade": 1, "extra_doors": 1},
 "variant": "base", "twin_group": null, "witness": {"scene_graph": 2, "pixels": 2}}
```

The other files in a task set:

| File | Contents |
|---|---|
| `plans.jsonl` | the full scene graph per plan |
| `images/` | what the model sees |
| `clean/` | what the witness checked |
| `manifest.json` | config, counts, rejection funnel, SHA-256 of every image and of `tasks.jsonl` |
| `evals/<model>/` | cached model replies (`responses.jsonl`) and run settings (`meta.json`) |
| `report.md`, `results.json` | findings tables |
| `dashboard.html` | one self-contained results page |

Label-free sets (from `meta` or `check`) add `meta_group`, `transform` and `relation` to each task. See [LABEL_FREE.md](LABEL_FREE.md).
