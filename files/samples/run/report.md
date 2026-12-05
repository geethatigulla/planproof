# PlanProof results

Task set: `samples/run` - 86 tasks on 24 images (seed 7).

## Accuracy by model

| model | n | accuracy | mean score |
|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 33 | 57.6% | 0.631 |
| gemini-gemini-3.5-flash-lite-blind | 33 | 9.1% | 0.121 |
| prior-majority | 86 | 17.4% | 0.198 |

## Accuracy by question family

| family | gemini-gemini-3.5-flash-lite | gemini-gemini-3.5-flash-lite-blind | prior-majority |
|---|---|---|---|
| area_audit | 80% | 20% | 45% |
| connected_rooms | 0% | 0% | 12% |
| direction | 40% | 0% | 12% |
| door_path | 100% | 100% | 22% |
| doors_of_room | 0% | 100% | 38% |
| entrance_room | 100% | 0% | 38% |
| extreme_room | 67% | 0% | 0% |
| room_area | 60% | 0% | 0% |
| room_count | 67% | 0% | 0% |
| total_doors | 33% | 0% | 0% |

## Accuracy by difficulty tier

| tier | gemini-gemini-3.5-flash-lite | gemini-gemini-3.5-flash-lite-blind | prior-majority |
|---|---|---|---|
| easy | 75% | 0% | 16% |
| medium | 69% | 23% | 18% |
| hard | 33% | 0% | 19% |

## Breaking-point curves (accuracy as each difficulty knob rises)

### gemini-gemini-3.5-flash-lite

- **n_rooms** - 3-4: 86% (n=7), 5-6: 50% (n=10), 7-8: 50% (n=10), 9-10: 50% (n=6)
- **degrade** - 0: 57% (n=14), 1: 82% (n=11), 2: 0% (n=3), 3: 40% (n=5)
- **show_dims (area tasks)** - False: 43% (n=7), True: 100% (n=6)
- **compass_rot (direction tasks)** - 0: 100% (n=2), 270: 0% (n=1), 90: 0% (n=2)
- **abbrev** - False: 44% (n=18), True: 73% (n=15)

### prior-majority

- **n_rooms** - 3-4: 17% (n=12), 5-6: 19% (n=26), 7-8: 17% (n=24), 9-10: 17% (n=24)
- **degrade** - 0: 15% (n=39), 1: 15% (n=27), 2: 38% (n=8), 3: 17% (n=12)
- **show_dims (area tasks)** - False: 14% (n=14), True: 23% (n=13)
- **compass_rot (direction tasks)** - 0: 0% (n=2), 180: 0% (n=1), 270: 50% (n=2), 90: 0% (n=3)
- **abbrev** - False: 18% (n=57), True: 17% (n=29)

## Does the model actually look? (accuracy with image minus without)

| family | gemini-gemini-3.5-flash-lite |
|---|---|
| area_audit | +60 pts |
| connected_rooms | +0 pts |
| direction | +40 pts |
| door_path | +0 pts |
| doors_of_room | -100 pts |
| entrance_room | +100 pts |
| extreme_room | +67 pts |
| room_area | +60 pts |
| room_count | +67 pts |
| total_doors | +33 pts |

## Minimal pairs (one door added, or a wrong total printed)

| model | pairs | both right | only one right | same answer to both |
|---|---|---|---|---|
| gemini-gemini-3.5-flash-lite | 2 | 50% | 50% | 50% |
| gemini-gemini-3.5-flash-lite-blind | 2 | 0% | 50% | 50% |
| prior-majority | 4 | 0% | 100% | 100% |

## Example failures

### gemini-gemini-3.5-flash-lite

- **direction** `fp00002_q1` - Using the north arrow, in which compass direction is the Kitchen from the Bedroom? Answer with one of N, NE, E, SE, S, SW, W, NW.  
  gold: `S` - model: `W`
- **total_doors** `fp00006_q0` - How many doors (door openings) are there in this floor plan in total, including the main entrance?  
  gold: `11` - model: `13`
- **room_area** `fp00007_q2` - What is the floor area of the Bedroom 2 in square metres, measured to wall centre-lines?  
  gold: `15.75` - model: `To determine the floor area of **Bedroom 2**, let's use the visual scale bar provided at the bottom of the floor plan.

1. **Scale Analysis:**
   - The scale bar shows lengths from $0$ to $4$ metres, `
- **connected_rooms** `fp00008_q3` - Which rooms can you walk into directly from the Bedroom 3 through a single door? List every such room (do not include 'outside').  
  gold: `['Kitchen', 'Living Room']` - model: `Living Room`
- **extreme_room** `fp00011_q3` - Which room has the largest floor area?  
  gold: `Bedroom 1` - model: `Living Room`
- **area_audit** `fp00011_t_p1` - The header states the sum of all room areas. Using the room sizes shown in the drawing, is that stated total correct to within 5%? Answer yes or no.  
  gold: `yes` - model: `No`
- **room_count** `fp00017_q1` - How many rooms are shown in this floor plan? Count every enclosed room, including bathrooms and stores.  
  gold: `6` - model: `5`
- **doors_of_room** `fp00018_q1` - How many doors open into the Bedroom 2? Count every door in its walls, including any door to the outside.  
  gold: `1` - model: `2`

### prior-majority

- **room_count** `fp00000_q1` - How many rooms are shown in this floor plan? Count every enclosed room, including bathrooms and stores.  
  gold: `7` - model: `4`
- **area_audit** `fp00000_q2` - The header states the sum of all room areas. Using the room sizes shown in the drawing, is that stated total correct to within 5%? Answer yes or no.  
  gold: `yes` - model: `no`
- **extreme_room** `fp00000_q3` - Which room has the largest floor area?  
  gold: `Dining` - model: `Bedroom`
- **entrance_room** `fp00001_q0` - The main entrance door (the only door in an outer wall) opens into which room?  
  gold: `Kitchen` - model: `Living Room`
- **room_area** `fp00001_q1` - What is the floor area of the Living Room in square metres, measured to wall centre-lines?  
  gold: `30.0` - model: `12.0`
- **connected_rooms** `fp00001_q2` - Which rooms can you walk into directly from the Kitchen through a single door? List every such room (do not include 'outside').  
  gold: `['Bedroom 2']` - model: `Living Room`
- **total_doors** `fp00001_q3` - How many doors (door openings) are there in this floor plan in total, including the main entrance?  
  gold: `10` - model: `4`
- **door_path** `fp00002_q0` - Starting outside the home, what is the minimum number of doors you must pass through to reach the Living Room? Count the main entrance.  
  gold: `1` - model: `2`
- **direction** `fp00002_q1` - Using the north arrow, in which compass direction is the Kitchen from the Bedroom? Answer with one of N, NE, E, SE, S, SW, W, NW.  
  gold: `S` - model: `N`
- **doors_of_room** `fp00005_q2` - How many doors open into the Living Room? Count every door in its walls, including any door to the outside.  
  gold: `3` - model: `2`
