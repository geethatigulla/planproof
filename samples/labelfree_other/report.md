# PlanProof results

Task set: `samples/labelfree_other` - 72 tasks on 52 images (label-free edited copies).

## Accuracy by model

| model | n | accuracy | mean score |
|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 18 | 55.6% | 0.630 |

## Accuracy by question family

| family | gemini-gemini-3.5-flash-lite |
|---|---|
| area_audit | 100% |
| connected_rooms | 0% |
| door_path | 50% |
| doors_of_room | 50% |
| entrance_room | 100% |
| extreme_room | 50% |
| room_area | 100% |
| room_count | 50% |
| total_doors | 0% |

## Accuracy by difficulty tier

| tier | gemini-gemini-3.5-flash-lite |
|---|---|
| easy | 60% |
| medium | 57% |
| hard | 50% |

## Breaking-point curves (accuracy as each difficulty knob rises)

### gemini-gemini-3.5-flash-lite

- **n_rooms** - 3-4: 100% (n=4), 5-6: 33% (n=6), 7-8: 75% (n=4), 9-10: 25% (n=4)
- **degrade** - 0: 67% (n=9), 1: 75% (n=4), 2: 0% (n=1), 3: 25% (n=4)
- **show_dims (area tasks)** - False: 75% (n=4), True: 100% (n=2)
- **compass_rot (direction tasks)** - 
- **abbrev** - False: 55% (n=11), True: 57% (n=7)

## Label-free check (same question, edited copies of the image)

Each edit (turning the whole sheet, a white border, JPEG) cannot change the true answer. If the model's answer changes, it is provably wrong at least once - no answer key needed.

| model | questions judged | provably wrong | unparsed |
|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 17 | 9 (53%) | 1 |

### gemini-gemini-3.5-flash-lite

| edit | answer changed |
|---|---|
| jpeg | 4/17 (24%) |
| pad | 4/17 (24%) |
| rot90 | 5/17 (29%) |

Answer key available for 17 questions: the model was wrong on at least one version of 10; the label-free check caught 9 of them (90%), with 0 false alarms.

| version | accuracy |
|---|---|
| orig | 10/17 (59%) |
| jpeg | 12/17 (71%) |
| pad | 10/17 (59%) |
| rot90 | 10/17 (59%) |

## Example failures

### gemini-gemini-3.5-flash-lite

- **total_doors** `fp00006_q0__orig` - How many doors (door openings) are there in this floor plan in total, including the main entrance?  
  gold: `11` - model: `12`
- **door_path** `fp00007_q1__orig` - Starting outside the home, what is the minimum number of doors you must pass through to reach the Bedroom 3? Count the main entrance.  
  gold: `4` - model: `To reach **Bedroom 3** from outside the home, counting the main entrance:

1. **Main entrance** (entering the home into the Living Room or Study/Kitchen via the main hallway/openings)
2. **Door from L`
- **connected_rooms** `fp00008_q3__orig` - Which rooms can you walk into directly from the Bedroom 3 through a single door? List every such room (do not include 'outside').  
  gold: `['Kitchen', 'Living Room']` - model: `Living Room`
- **extreme_room** `fp00011_q3__orig` - Which room has the largest floor area?  
  gold: `Bedroom 1` - model: `Living Room`
- **room_count** `fp00017_q1__orig` - How many rooms are shown in this floor plan? Count every enclosed room, including bathrooms and stores.  
  gold: `6` - model: `5`
- **doors_of_room** `fp00018_q1__orig` - How many doors open into the Bedroom 2? Count every door in its walls, including any door to the outside.  
  gold: `1` - model: `2`
