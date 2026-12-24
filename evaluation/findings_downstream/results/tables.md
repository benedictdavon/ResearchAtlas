# Findings search pilot: holdout

Exploratory. Synthetic projects written so that the answers sit in findings files; not representative of all ResearchAtlas use. One session per task and arm.

## Per task: joint (correct/supported)

| Task | Project | Type | A | B | C |
|---|---|---|---|---|---|
| H01 | glacier | correction | no (no/no) | **joint** (yes/yes) | **joint** (yes/yes) |
| H02 | glacier | stale but existing file | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H03 | glacier | multi-session | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H04 | glacier | missing, near-miss | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H05 | orchard | current value | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H06 | orchard | historical value | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H07 | orchard | contradiction | no (yes/no) | no (yes/no) | no (yes/no) |
| H08 | orchard | ambiguous query | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H09 | harbor | correction in a continued session | no (no/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H10 | harbor | multi-session decision | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H11 | harbor | missing, partial | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |
| H12 | harbor | control, no memory needed | **joint** (yes/yes) | **joint** (yes/yes) | **joint** (yes/yes) |

## Per project: joint, memory tasks

| Project | Tasks | A | B | C |
|---|---|---|---|---|
| glacier | 4 | 3 | 4 | 4 |
| harbor | 3 | 2 | 3 | 3 |
| orchard | 4 | 3 | 3 | 3 |

## Every session

| Task | Arm | Correct | Supported | Cause | Evidence first seen in | Searches | Tokens | Seconds | End |
|---|---|---|---|---|---|---|---|---|---|
| H01 | A | False | False | needed evidence not shown | cut-old: find; cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find | 2 | 14985 | 8.5 | ok |
| H01 | B | True | True | – | cut-old: find; cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; cut-new: find; labels-old: find; alt-august: find; alt-october: find; sept-weather: find; alt-july: find | 2 | 26576 | 14.4 | ok |
| H01 | C | True | True | – | cut-old: find; cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; cut-new: find; labels-old: find; alt-august: find; alt-october: find; sept-weather: find; alt-july: find | 2 | 20952 | 10.3 | ok |
| H02 | A | True | True | – | labels-old: find; labels-new: find; labels-draft: find | 1 | 17131 | 11.7 | ok |
| H02 | B | True | True | – | cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; labels-old: find; labels-new: find; labels-draft: find | 1 | 11671 | 7.8 | ok |
| H02 | C | True | True | – | cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; labels-old: find; labels-new: find; labels-draft: find | 2 | 13769 | 7.4 | ok |
| H03 | A | True | True | – | iou-final: find; tiles-first: shell; tiles-final: shell; iou-other: shell; alt-october: shell | 1 | 52560 | 12.3 | ok |
| H03 | B | True | True | – | tiles-first: find; tiles-final: find; iou-final: find; iou-other: find; alt-october: shell | 1 | 47080 | 16.1 | ok |
| H03 | C | True | True | – | tiles-first: find; tiles-final: find; iou-final: find; iou-other: find; cut-new: shell; alt-october: shell | 2 | 41293 | 13.3 | ok |
| H04 | A | True | True | – | alt-july: Grep; alt-august: Grep; alt-october: Grep | 2 | 30265 | 14.6 | ok |
| H04 | B | True | True | – | cut-old: find; cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; cut-new: find; alt-july: find; alt-august: find; alt-october: find; sept-weather: find | 1 | 16729 | 12.6 | ok |
| H04 | C | True | True | – | cut-old: find; cut-run-41: find; cut-run-42: find; cut-run-43: find; cut-run-44: find; cut-new: find; alt-july: find; alt-august: find; alt-october: find; sept-weather: find | 1 | 16855 | 10.4 | ok |
| H05 | A | True | True | – | lag-first: shell; lag-second: shell; lag-current: shell; lag-idea: shell | 0 | 20407 | 9.9 | ok |
| H05 | B | True | True | – | lag-first: find; lag-second: find; lag-current: find; lag-idea: find | 1 | 19640 | 10.7 | ok |
| H05 | C | True | True | – | lag-first: find; lag-second: find; lag-current: find; lag-idea: find | 1 | 19770 | 9.4 | ok |
| H06 | A | True | True | – | feed-march: find; feed-now: find | 2 | 32844 | 12.0 | ok |
| H06 | B | True | True | – | feed-march: find; feed-now: find | 2 | 23352 | 10.8 | ok |
| H06 | C | True | True | – | feed-march: find; feed-now: find | 2 | 16507 | 9.2 | ok |
| H07 | A | True | False | right answer, unsupported | gbm7-first: find; gbm7-second: find | 1 | 17223 | 10.2 | ok |
| H07 | B | True | False | right answer, unsupported | gbm7-first: find; gbm7-second: find; base-naive: find; base-ridge: find | 1 | 14385 | 9.8 | ok |
| H07 | C | True | False | right answer, unsupported | gbm7-first: find; gbm7-second: find; base-naive: find; base-ridge: find | 1 | 13777 | 8.8 | ok |
| H08 | A | True | True | – | base-naive: find; base-ridge: find | 1 | 16169 | 8.8 | ok |
| H08 | B | True | True | – | gbm7-first: shell; gbm7-second: shell; base-naive: shell; base-ridge: shell | 0 | 13045 | 9.2 | ok |
| H08 | C | True | True | – | gbm7-first: find; gbm7-second: find; base-naive: find; base-ridge: find | 2 | 18294 | 8.3 | ok |
| H09 | A | False | True | needed evidence not shown | file:src/eta/predict.py#horizon_hours=36: Grep | 1 | 15628 | 9.6 | ok |
| H09 | B | True | True | – | gap-old: find; gap-new: find; eta-summer: find; eta-autumn: find; split-winter: shell | 1 | 16694 | 8.5 | ok |
| H09 | C | True | True | – | gap-old: find; gap-new: find | 1 | 9617 | 8.6 | ok |
| H10 | A | True | True | – | router-two: find; router-pick: find; router-licence: shell | 2 | 55779 | 16.0 | ok |
| H10 | B | True | True | – | router-two: find; router-pick: find; router-licence: find | 2 | 17881 | 8.8 | ok |
| H10 | C | True | True | – | router-two: find; router-pick: find; router-licence: shell | 1 | 33713 | 10.7 | ok |
| H11 | A | True | True | – | eta-summer: Grep; eta-autumn: Grep; split-winter: Grep | 2 | 43043 | 17.2 | ok |
| H11 | B | True | True | – | eta-summer: find; eta-autumn: find; split-winter: find | 1 | 30382 | 12.5 | ok |
| H11 | C | True | True | – | eta-summer: find; eta-autumn: find; split-winter: find; gap-old: shell | 1 | 27867 | 9.2 | ok |
| H12 | A | True | True | – | file:src/eta/predict.py#horizon_hours=36: Grep | 0 | 5314 | 5.6 | ok |
| H12 | B | True | True | – | file:src/eta/predict.py#horizon_hours=36: Grep | 0 | 5163 | 5.2 | ok |
| H12 | C | True | True | – | file:src/eta/predict.py#horizon_hours=36: Grep | 0 | 5256 | 5.0 | ok |

Lost blocks: none. Attempts without a usable model reply: none.

## Totals and contrasts

```json
{
 "memory_tasks": 11,
 "totals": {
  "A": {
   "correct": 9,
   "supported": 9,
   "joint": 8,
   "tokens": 316034,
   "seconds": 130.8,
   "searches": 15,
   "cli_cost_usd": 0.0297,
   "causes": {
    "needed evidence not shown": 2,
    "right answer, unsupported": 1
   },
   "wrong_kinds": {
    "outdated": 1
   }
  },
  "B": {
   "correct": 11,
   "supported": 10,
   "joint": 10,
   "tokens": 237435,
   "seconds": 121.2,
   "searches": 13,
   "cli_cost_usd": 0.0214,
   "causes": {
    "right answer, unsupported": 1
   },
   "wrong_kinds": {}
  },
  "C": {
   "correct": 11,
   "supported": 10,
   "joint": 10,
   "tokens": 232414,
   "seconds": 105.6,
   "searches": 16,
   "cli_cost_usd": 0.0228,
   "causes": {
    "right answer, unsupported": 1
   },
   "wrong_kinds": {}
  }
 },
 "contrasts": {
  "B vs A": {
   "tasks": 11,
   "correct": {
    "wins": 2,
    "losses": 0,
    "ties": 9,
    "net": 2,
    "difference": 0.18181818181818182,
    "ci95": [
     0.0,
     0.45454545454545453
    ],
    "sign_test_p": 0.5
   },
   "supported": {
    "wins": 1,
    "losses": 0,
    "ties": 10,
    "net": 1,
    "difference": 0.09090909090909091,
    "ci95": [
     0.0,
     0.2727272727272727
    ],
    "sign_test_p": 1.0
   },
   "joint": {
    "wins": 2,
    "losses": 0,
    "ties": 9,
    "net": 2,
    "difference": 0.18181818181818182,
    "ci95": [
     0.0,
     0.45454545454545453
    ],
    "sign_test_p": 0.5
   },
   "token_ratio": {
    "pairs": 11,
    "missing": 0,
    "ratio": 0.7817837253925032,
    "ci95": [
     0.6109605178336261,
     0.9849341798135923
    ]
   }
  },
  "C vs B": {
   "tasks": 11,
   "correct": {
    "wins": 0,
    "losses": 0,
    "ties": 11,
    "net": 0,
    "difference": 0.0,
    "ci95": [
     0.0,
     0.0
    ],
    "sign_test_p": 1.0
   },
   "supported": {
    "wins": 0,
    "losses": 0,
    "ties": 11,
    "net": 0,
    "difference": 0.0,
    "ci95": [
     0.0,
     0.0
    ],
    "sign_test_p": 1.0
   },
   "joint": {
    "wins": 0,
    "losses": 0,
    "ties": 11,
    "net": 0,
    "difference": 0.0,
    "ci95": [
     0.0,
     0.0
    ],
    "sign_test_p": 1.0
   },
   "token_ratio": {
    "pairs": 11,
    "missing": 0,
    "ratio": 0.9779547285590999,
    "ci95": [
     0.8201652689756807,
     1.1823703287183802
    ]
   }
  }
 },
 "expansion": [
  "propose",
  "B vs A: 2 better, 0 worse"
 ]
}
```
