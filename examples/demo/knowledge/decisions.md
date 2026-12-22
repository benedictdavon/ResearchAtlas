# Decisions

One heading per decision; the current line first (knowledge-format.md).

## Evaluation split
- **Current:** evaluate on leave-one-site-out folds `BS/data/splits/site_folds.json`. Accepted 2026-03-15.
  [copilot:c41e9b07 2026-03-15]
- **Rejected:** random clip-level split, because site acoustics leak into the test set. [copilot:c41e9b07 2026-03-15]

## Species labels
- **Current:** labels v2 replace v1 after the `site_b` relabel. Accepted 2026-03-09. [claude:8d2f4c1a 2026-03-09]
- **Superseded:** labels v1, removed 2026-03-09 (`site_b` clips 40-80 mislabeled). [codex:019c3a1e-5b2f 2026-03-02]

## CNN baseline result
- **Uncertain:** "the CNN baseline reaches 0.71" holds only on a random split; rerun on site folds is exp014.
  [claude:8d2f4c1a 2026-03-09]
