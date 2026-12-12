# exp014-cnn-site
Project: birdsong
Owner: worker-1
State revision read: 4
Branch and commit: main @ 3f9c2e1
Scope: rerun the CNN baseline on site folds; write only experiments/exp014_cnn_site/
Status: waiting
Last checked UTC: 2026-03-16T09:55:00Z
Inputs: labels v2, split site_folds.json fold_0 and fold_1, seed 937, config exp012 unchanged
Job identity: runner demo-local, run 14
Observed: fold_0 finished; fold_1 started. [file:experiments/exp014_cnn_site/progress.json]
Attempted: training launched once for both folds; exit code unknown.
Do not repeat: job submission. Confirm run 14 is gone before any retry.
Next safe action: check run 14 on demo-local, then read experiments/exp014_cnn_site/results.json if it exists.
Acceptance: results.json with run 14, labels v2, site folds, seed 937, both folds, finite macro-F1.
