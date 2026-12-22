# Project state
Updated UTC: 2026-03-16T10:00:00Z
Revision: 4
Project: birdsong
Base: main @ 3f9c2e1
Objective: compare the CNN baseline with BEATs (exp013) on the leave-one-site-out split.
Constraints: labels v2, split `BS/data/splits/site_folds.json` ✓ 2026-03-16, one training job at a time on demo-local.
Current decision: decisions.md#evaluation-split [copilot:c41e9b07 2026-03-15]
Last verified: exp013 BEATs macro-F1 0.78 on site folds. [file:experiments/exp013_beats_finetune/results.json]
Active task: exp014-cnn-site, owner worker-1, handovers/exp014-cnn-site.md
Blocked: the exp012 vs. exp013 comparison waits for exp014; exp012's 0.71 used a random split.
Next safe action: check the state of run 14 on demo-local before anything else; do not start a second run.
