# Synthetic controlled evaluation example

This example contains only invented history text and labels. Run it from the ResearchAtlas repository:

    python evaluation/memory_experiments/examples/controlled/run_synthetic.py

It writes inputs, frozen contexts, and retrieval diagnostics into a fresh TemporaryDirectory, then removes that
directory when it exits. The freeze command runs before the script creates the scoring labels. No model, provider,
network service, benchmark data, or external adapter is used.
