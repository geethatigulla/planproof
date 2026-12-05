# PlanProof results

Task set: `samples/labelfree_directions` - 38 tasks on 38 images (label-free edited copies).

## Accuracy by model

| model | n | accuracy | mean score |
|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 8 | 12.5% | 0.125 |

## Accuracy by question family

| family | gemini-gemini-3.5-flash-lite |
|---|---|
| direction | 12% |

## Accuracy by difficulty tier

| tier | gemini-gemini-3.5-flash-lite |
|---|---|
| easy | - |
| medium | 0% |
| hard | 14% |

## Breaking-point curves (accuracy as each difficulty knob rises)

### gemini-gemini-3.5-flash-lite

- **n_rooms** - 3-4: 0% (n=1), 5-6: 0% (n=1), 7-8: 33% (n=3), 9-10: 0% (n=3)
- **degrade** - 0: 0% (n=3), 1: 100% (n=1), 2: 0% (n=2), 3: 0% (n=2)
- **show_dims (area tasks)** - 
- **compass_rot (direction tasks)** - 0: 50% (n=2), 180: 0% (n=1), 270: 0% (n=2), 90: 0% (n=3)
- **abbrev** - False: 12% (n=8)

## Label-free check (same question, edited copies of the image)

Each edit (turning the whole sheet, a white border, JPEG) cannot change the true answer. If the model's answer changes, it is provably wrong at least once - no answer key needed.

| model | questions judged | provably wrong | unparsed |
|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 8 | 8 (100%) | 0 |

### gemini-gemini-3.5-flash-lite

| edit | answer changed |
|---|---|
| north_up | 6/6 (100%) |
| rot180 | 8/8 (100%) |
| rot270 | 8/8 (100%) |
| rot90 | 8/8 (100%) |

Answer key available for 8 questions: the model was wrong on at least one version of 8; the label-free check caught 8 of them (100%), with 0 false alarms.

| version | accuracy |
|---|---|
| orig | 1/8 (12%) |
| north_up | 4/6 (67%) |
| rot180 | 1/8 (12%) |
| rot270 | 2/8 (25%) |
| rot90 | 2/8 (25%) |

**North-up test** (6 questions on plans whose arrow is turned): 0 right as drawn, 4 right after turning the sheet so north points up.

**Turn-away test** (2 direction questions on north-up plans): 1 right as drawn, 0 right after turning the sheet 90 deg.

## Example failures

### gemini-gemini-3.5-flash-lite

- **direction** `fp00002_q1__orig` - Using the north arrow, in which compass direction is the Kitchen from the Bedroom? Answer with one of N, NE, E, SE, S, SW, W, NW.  
  gold: `S` - model: `W`
