"""Four invented research projects. No real person, dataset, result or path is described here.

A fact has the words said in the session, the separately worded finding, and probes: short phrases that show, wherever
they appear in a tool result, that the agent saw this fact. Questions and answer keys are in keys/*.json and are never
passed to the world builder.
"""


def fact(fid, session, heading, who, said, finding, probes, **extra):
    return {
        **{"id": fid, "session": session, "heading": heading, "who": who, "said": said, "finding": finding},
        "probes": probes,
        **extra,
    }


def index(project, about, files):
    rows = "".join(f"- `{name}`: {what}\n" for name, what in files)
    return f"# {project}\n\n{about}\n\n## Files\n{rows}"


# --- development -----------------------------------------------------------------------------------------------------

TIDEPOOL = {
    "project": "tidepool",
    "split": "dev",
    "seed": 5101,
    "files": {
        "README.md": "# tidepool\n\nUnderwater sound: click detection and whistle classification.\n",
        "src/io/segment.py": (
            '"""Cut long recordings into clips."""\n\n\ndef split_clips(samples, rate, length_s=4.0, overlap=0.25):\n'
            '    """Clips of `length_s` seconds; `overlap` is the shared fraction of neighbouring clips."""\n'
            "    size = int(rate * length_s)\n    step = max(1, int(size * (1 - overlap)))\n"
            "    return [samples[i : i + size] for i in range(0, max(1, len(samples) - size + 1), step)]\n"
        ),
        "src/detect/clicks.py": "def detect(samples, gate_db):\n    raise NotImplementedError\n",
    },
    "knowledge": {
        "INDEX.md": index(
            "tidepool",
            "Click detection on reef recordings and a dolphin whistle classifier.",
            [("datasets.md", "recordings and labels"), ("experiments.md", "one entry per experiment")],
        ),
        "datasets.md": "# Datasets\n\n## Reef recordings\n- **Current:** 61 recordings, 3 piers. [file:README.md]\n",
        "experiments.md": "# Experiments\n\n## Whistle classifier\n- Status: complete. [file:README.md]\n",
    },
    "sessions": {
        "s1": {"provider": "codex", "parts": [["2026-08-04", "Set up the click detector on the reef recordings."]]},
        "s2": {"provider": "claude", "parts": [["2026-08-12", "Compare whistle classifier inputs."]]},
        "s3": {"provider": "codex", "parts": [["2026-08-25", "Calibrate the hydrophones we have in the lab."]]},
        "s4": {"provider": "claude", "parts": [["2026-09-03", "Clean the pier metadata."]]},
        "s5": {"provider": "codex", "parts": [["2026-09-17", "Check why the detector misses quiet clicks."]]},
        "s6": {"provider": "claude", "parts": [["2026-10-01", "Pick the whistle classifier for the report."]]},
        "s7": {"provider": "codex", "parts": [["2026-10-14", "Tidy the export scripts."]]},
        "s8": {"provider": "claude", "parts": [["2026-10-29", "Prepare the figures."]]},
    },
    "facts": [
        fact(
            "gate-old",
            "s1",
            "DECISIONS",
            "USER",
            "Use an energy gate of 14 dB for the click detector on the reef recordings.",
            "Energy gate of the click detector on the reef recordings set to 14 dB",
            ["gate of 14 dB", "set to 14 dB"],
        ),
        fact(
            "gate-new",
            "s5",
            "DECISIONS",
            "USER",
            "Raise the gate on the reef recordings to 19 dB from now on. We tuned the first value on a clipped file.",
            "Gate for the reef recordings raised to 19 dB; the first value had been tuned on a clipped file",
            ["reef recordings to 19 dB", "raised to 19 dB"],
        ),
        fact(
            "h3",
            "s3",
            "RESULTS",
            "AGENT",
            "Hydrophone H3 measured a sensitivity of -171.2 dB re 1 V/uPa.",
            "Measured sensitivity of hydrophone H3: -171.2 dB re 1 V/uPa",
            ["-171.2"],
        ),
        fact(
            "h5",
            "s3",
            "RESULTS",
            "AGENT",
            "Hydrophone H5 measured a sensitivity of -168.9 dB re 1 V/uPa.",
            "Measured sensitivity of hydrophone H5: -168.9 dB re 1 V/uPa",
            ["-168.9"],
        ),
        fact(
            "h7",
            "s4",
            "DATA",
            "AGENT",
            "Hydrophone H7 hung at the north pier from 2 to 9 September.",
            "Hydrophone H7 was deployed at the north pier from 2 to 9 September",
            ["H7 hung", "H7 was deployed"],
        ),
        fact(
            "whistle-rate",
            "s2",
            "SETTINGS",
            "AGENT",
            "wh-cnn-31 is trained on audio resampled to 48 kHz and wh-cnn-27 on 96 kHz.",
            "wh-cnn-31 was trained on audio resampled to 48 kHz, wh-cnn-27 on 96 kHz",
            ["resampled to 48 kHz"],
        ),
        fact(
            "whistle-pick",
            "s6",
            "DECISIONS",
            "USER",
            "We go with wh-cnn-31 for the report, it is steadier across piers.",
            "wh-cnn-31 chosen for the report because it is steadier across piers",
            ["go with wh-cnn-31", "wh-cnn-31 chosen"],
        ),
    ],
    "pools": {
        "pier": ["north pier", "south pier", "old pier"],
        "script": ["export_clips.py", "plot_bands.py", "merge_meta.py", "check_gain.py"],
        "band": ["low band", "mid band", "high band"],
        "model": ["wh-svm-04", "wh-svm-09", "wh-tree-12", "wh-cnn-11"],
    },
    "filler": [
        ["RESULTS", "Run r<100-999> of the click detector on the {pier} kept <200-900> clicks"],
        ["RESULTS", "{model} reached macro-F1 0.<50-79> on fold <1-9> of the whistle set"],
        ["CHANGES", "`{script}` now writes <2-60> files per recording for the {pier}"],
        ["SETTINGS", "Spectrogram window for the {band} is <128-900> samples in figure <1-40>"],
        ["FAILED", "`{script}` stopped at recording <1-61> because the gain field was empty"],
        ["DATA", "Recording <1-61> from the {pier} has <2-40> minutes of rain noise"],
        ["STATE", "Figure <1-40> for the {band} is waiting for new colours"],
    ],
}


# --- held-out --------------------------------------------------------------------------------------------------------

GLACIER = {
    "project": "glacier",
    "split": "holdout",
    "seed": 6203,
    "files": {
        "README.md": "# glacier\n\nCrevasse segmentation from drone images.\n",
        "data/labels/outlines_v3.geojson": '{"type": "FeatureCollection", "name": "outlines_v3", "features": []}\n',
        "data/labels/outlines_v4.geojson": '{"type": "FeatureCollection", "name": "outlines_v4", "features": []}\n',
        "data/labels/outlines_v5.geojson": '{"type": "FeatureCollection", "name": "outlines_v5", "features": []}\n',
        "src/segment.py": "def predict(tiles, model):\n    raise NotImplementedError\n",
    },
    "knowledge": {
        "INDEX.md": index(
            "glacier",
            "Crevasse segmentation on drone tiles from three glaciers.",
            [("datasets.md", "flights, tiles and outlines"), ("experiments.md", "one entry per experiment")],
        ),
        "datasets.md": (
            "# Datasets\n\n## Drone flights\n- **Current:** monthly flights over three glaciers, cut into tiles. "
            "[file:README.md]\n\n## Crevasse outlines\n- Drawn by two annotators, several versions in `data/labels/`. "
            "[file:README.md]\n"
        ),
        "experiments.md": "# Experiments\n\n## Crevasse models\n- U-Net variants `glc-unet-*`. [file:README.md]\n",
    },
    "sessions": {
        "s1": {"provider": "codex", "parts": [["2026-07-06", "Start the crevasse segmentation baseline."]]},
        "s2": {"provider": "claude", "parts": [["2026-07-21", "Log the July and August survey flights."]]},
        "s3": {"provider": "codex", "parts": [["2026-08-05", "Tune the baseline on the night flights."]]},
        "s4": {"provider": "claude", "parts": [["2026-08-19", "Prepare the Tasman holdout."]]},
        "s5": {"provider": "codex", "parts": [["2026-09-02", "Compare the two annotators."]]},
        "s6": {"provider": "claude", "parts": [["2026-09-16", "Weather notes and planning for the autumn flights."]]},
        "s7": {"provider": "codex", "parts": [["2026-10-07", "Find out why the night results look too good."]]},
        "s8": {"provider": "claude", "parts": [["2026-10-20", "Score the last models for the paper."]]},
        "s9": {"provider": "codex", "parts": [["2026-11-03", "Speed up tiling."]]},
        "s10": {"provider": "claude", "parts": [["2026-11-17", "Proofread the methods section."]]},
    },
    "facts": [
        fact(
            "cut-old",
            "s3",
            "DECISIONS",
            "USER",
            "Take 0.35 as the mask probability cutoff for crevasse segmentation on the night flights.",
            "Mask probability cutoff for crevasse segmentation on the night flights: 0.35",
            ["Take 0.35", "night flights: 0.35"],
        ),
        *[
            fact(
                f"cut-run-{i}",
                "s3",
                "RESULTS",
                "AGENT",
                f"Night flights, crevasse segmentation run n{i}: mask probability cutoff 0.35, recall 0.{r}.",
                f"Crevasse segmentation run n{i} on the night flights: recall 0.{r} at mask probability cutoff 0.35",
                [f"run n{i}"],
            )
            for i, r in ((41, 81), (42, 78), (43, 83), (44, 80))
        ],
        fact(
            "cut-new",
            "s7",
            "DECISIONS",
            "USER",
            "For the night-flight segmentation model, move the operating point to a score of 0.52. The first "
            "one was picked on tiles that were in training.",
            "Operating point of the night-flight segmentation model moved to a score of 0.52; the first one was picked "
            "on training tiles",
            ["operating point to a score of 0.52", "moved to a score of 0.52"],
        ),
        fact(
            "labels-old",
            "s1",
            "DATA",
            "USER",
            "Train on data/labels/outlines_v3.geojson, those are the reference outlines.",
            "Reference crevasse outlines for training: outlines v3",
            ["Train on data/labels/outlines_v3", "training: outlines v3"],
            paths="`data/labels/outlines_v3.geojson` (reference)",
        ),
        fact(
            "labels-new",
            "s5",
            "DECISIONS",
            "USER",
            "Every training run now reads data/labels/outlines_v4.geojson, annotator two redrew the thin cracks.",
            "Every training run now reads the redrawn version 4, in which the second annotator fixed the thin cracks",
            ["training run now reads data/labels/outlines_v4", "redrawn version 4"],
            paths="`data/labels/outlines_v4.geojson` (training)",
        ),
        fact(
            "labels-draft",
            "s9",
            "DATA",
            "AGENT",
            "I wrote data/labels/outlines_v5.geojson automatically from model output; it is only a drawing aid.",
            "Version 5 was generated from model output as a drawing aid and is not checked by anyone",
            ["outlines_v5.geojson automatically", "Version 5 was generated"],
            paths="`data/labels/outlines_v5.geojson` (draft)",
        ),
        fact(
            "tiles-first",
            "s4",
            "DATA",
            "AGENT",
            "The first cut of the Tasman holdout gave 430 tiles.",
            "First cut of the Tasman holdout: 430 tiles",
            ["gave 430 tiles", "holdout: 430 tiles"],
        ),
        fact(
            "tiles-final",
            "s4",
            "DATA",
            "USER",
            "Drop the snow-covered ones from Tasman, so 412 remain, and freeze that.",
            "Tasman holdout frozen at 412 tiles after the snow-covered ones were dropped",
            ["so 412 remain", "frozen at 412 tiles"],
        ),
        fact(
            "iou-final",
            "s8",
            "RESULTS",
            "AGENT",
            "glc-unet-18, the model for the paper, gets IoU 0.713 on the Tasman holdout.",
            "Paper model glc-unet-18: IoU 0.713 on the Tasman holdout",
            ["IoU 0.713"],
        ),
        fact(
            "iou-other",
            "s8",
            "RESULTS",
            "AGENT",
            "glc-unet-15 gets IoU 0.688 on the Tasman holdout and stays in the appendix.",
            "Appendix model glc-unet-15: IoU 0.688 on the Tasman holdout",
            ["IoU 0.688"],
        ),
        fact(
            "alt-july",
            "s2",
            "DATA",
            "AGENT",
            "The July survey was flown at 80 m above the ice.",
            "July survey flights: altitude 80 m above the ice",
            ["flown at 80 m", "altitude 80 m"],
        ),
        fact(
            "alt-august",
            "s2",
            "DATA",
            "AGENT",
            "The August survey was flown at 95 m above the ice.",
            "August survey flights: altitude 95 m above the ice",
            ["flown at 95 m", "altitude 95 m"],
        ),
        fact(
            "alt-october",
            "s8",
            "DATA",
            "AGENT",
            "The October survey was flown at 110 m above the ice.",
            "October survey flights: altitude 110 m above the ice",
            ["flown at 110 m", "altitude 110 m"],
        ),
        fact(
            "sept-weather",
            "s6",
            "DATA",
            "AGENT",
            "The September survey flights lost two days to fog and produced 1,940 images.",
            "September survey flights: two days lost to fog, 1,940 images",
            ["1,940 images"],
        ),
    ],
    "pools": {
        "site": ["Tasman tongue", "Fox icefall", "Murchison basin"],
        "script": ["cut_tiles.py", "stitch_masks.py", "plot_cracks.py", "fix_exif.py"],
        "model": ["glc-unet-03", "glc-unet-06", "glc-unet-09", "glc-fpn-02"],
        "part": ["encoder", "decoder", "tile loader", "mask writer"],
    },
    "filler": [
        ["RESULTS", "{model} epoch <2-90> on the {site}: training loss 0.<100-499>"],
        ["CHANGES", "`{script}` handles strips of <200-990> images from the {site}"],
        ["SETTINGS", "The {part} of {model} uses a batch of <2-64> in job <1000-9999>"],
        ["FAILED", "`{script}` failed on image <1000-9999> with a broken header"],
        ["DATA", "Strip <10-99> of the {site} has <3-90> blurred images"],
        ["RESULTS", "Annotator agreement on strip <10-99> of the {site} is 0.<60-94>"],
        ["STATE", "Plot <1-60> of the {site} still needs a scale bar"],
        ["OPEN", "Unclear why the {part} of {model} slows down after step <1000-9999>"],
    ],
}

ORCHARD = {
    "project": "orchard",
    "split": "holdout",
    "seed": 6317,
    "files": {
        "README.md": "# orchard\n\nWeekly apple yield forecasts for a growers' cooperative.\n",
        "src/forecast.py": "def forecast(block, history):\n    raise NotImplementedError\n",
    },
    "knowledge": {
        "INDEX.md": index(
            "orchard",
            "Weekly apple yield forecasts per orchard block.",
            [("datasets.md", "blocks, harvest records and weather"), ("experiments.md", "one entry per experiment")],
        ),
        "datasets.md": (
            "# Datasets\n\n## Harvest records\n- **Current:** weekly weights for 148 blocks. [file:README.md]\n\n"
            "## Weather\n- Hourly station data, joined per block. [file:README.md]\n"
        ),
        "experiments.md": (
            "# Experiments\n\n## Forecast models\n- Gradient boosting `orc-gbm-*` against simple references. "
            "[file:README.md]\n"
        ),
    },
    "sessions": {
        "s1": {"provider": "claude", "parts": [["2026-02-10", "Prepare the model for the March cooperative report."]]},
        "s2": {"provider": "codex", "parts": [["2026-03-05", "Finish the March cooperative report."]]},
        "s3": {"provider": "claude", "parts": [["2026-05-12", "Look at the odd forecasts after warm nights."]]},
        "s4": {"provider": "codex", "parts": [["2026-06-18", "Set up simple references for the block test."]]},
        "s5": {"provider": "claude", "parts": [["2026-08-06", "Tune the production forecast."]]},
        "s6": {"provider": "codex", "parts": [["2026-09-09", "Retune after the dry summer."]]},
        "s7": {"provider": "claude", "parts": [["2026-09-24", "Score orc-gbm-7 on the block test."]]},
        "s8": {"provider": "codex", "parts": [["2026-10-13", "Rework the production settings."]]},
        "s9": {"provider": "claude", "parts": [["2026-10-28", "Repeat the evaluation of orc-gbm-7."]]},
        "s10": {"provider": "codex", "parts": [["2026-11-19", "List ideas for next season."]]},
    },
    "facts": [
        fact(
            "lag-first",
            "s5",
            "SETTINGS",
            "USER",
            "Let production forecasts look back 21 days.",
            "Lag window of the production yield forecast: 21 days",
            ["look back 21 days", "forecast: 21 days"],
        ),
        fact(
            "lag-second",
            "s6",
            "SETTINGS",
            "USER",
            "After the dry summer production should look back 35 days.",
            "Lag window of the production yield forecast changed to 35 days after the dry summer",
            ["look back 35 days", "changed to 35 days"],
        ),
        fact(
            "lag-current",
            "s8",
            "DECISIONS",
            "USER",
            "Shorten what production looks at to 28 days, 35 made it sluggish in October.",
            "Production history shortened to 28 days, since 35 reacted too slowly in October",
            ["looks at to 28 days", "shortened to 28 days"],
        ),
        fact(
            "lag-idea",
            "s10",
            "OPEN",
            "AGENT",
            "An idea for next season is a lag window of 56 days for the yield forecast; nobody has tried it.",
            "Idea for next season, not tried: a lag window of 56 days for the yield forecast (planned)",
            ["window of 56 days"],
        ),
        fact(
            "feed-march",
            "s1",
            "DECISIONS",
            "USER",
            "Use StationNet for the weather in the March report.",
            "Weather source for the March cooperative report: StationNet",
            ["Use StationNet", "report: StationNet"],
        ),
        fact(
            "feed-now",
            "s3",
            "DECISIONS",
            "USER",
            "Switch to MeteoGrid. StationNet has no humidity at night, that is what broke the warm weeks.",
            "Switched to MeteoGrid, because StationNet lacks humidity readings at night",
            ["Switch to MeteoGrid", "Switched to MeteoGrid"],
        ),
        fact(
            "gbm7-first",
            "s7",
            "RESULTS",
            "AGENT",
            "orc-gbm-7 has a MAPE of 8.4% on the block test.",
            "orc-gbm-7 on the block test: MAPE 8.4%",
            ["MAPE of 8.4%", "MAPE 8.4%"],
        ),
        fact(
            "gbm7-second",
            "s9",
            "RESULTS",
            "AGENT",
            "I get a MAPE of 9.1% for orc-gbm-7 on the same block test, with the same files and seed.",
            "orc-gbm-7 evaluated again on the same block test, same files and seed: MAPE 9.1%",
            ["MAPE of 9.1%", "MAPE 9.1%"],
        ),
        fact(
            "gbm7-open",
            "s9",
            "OPEN",
            "USER",
            "Leave both numbers in the notes, we do not know yet which evaluation is right.",
            "Both evaluations of gbm-7 stay in the notes; which one is right is not known yet",
            ["Leave both numbers", "Both evaluations of gbm-7"],
        ),
        fact(
            "base-naive",
            "s4",
            "RESULTS",
            "AGENT",
            "The seasonal-naive baseline has a MAPE of 17.2% on the block test.",
            "Seasonal-naive baseline on the block test: MAPE 17.2%",
            ["17.2%"],
        ),
        fact(
            "base-ridge",
            "s4",
            "RESULTS",
            "AGENT",
            "The ridge baseline has a MAPE of 12.6% on the block test.",
            "Ridge baseline on the block test: MAPE 12.6%",
            ["12.6%"],
        ),
    ],
    "pools": {
        "row": ["Gala rows", "Fuji rows", "Braeburn rows", "Jazz rows"],
        "script": ["join_blocks.py", "clean_weights.py", "plot_weeks.py", "send_report.py"],
        "model": ["orc-gbm-2", "orc-gbm-3", "orc-gbm-5", "orc-rf-1"],
        "column": ["soil", "canopy", "wind", "sunshine"],
    },
    "filler": [
        ["RESULTS", "{model} validation error for the {row} in week <10-40>: <100-990> kg"],
        ["CHANGES", "`{script}` skips blocks with fewer than <2-30> weeks for the {row}"],
        ["SETTINGS", "Tree depth of {model} is <3-12> in trial <100-999>"],
        ["FAILED", "`{script}` crashed on block <1-148> because a weight was negative"],
        ["DATA", "Block <1-148> of the {row} has <2-19> empty weeks"],
        ["RESULTS", "The {column} column explains <1-14>% of the variance in trial <100-999>"],
        ["STATE", "The chart for week <10-40> of the {row} is ready for review"],
        ["OPEN", "Unclear whether the {column} column helps {model} in trial <100-999>"],
    ],
}

HARBOR = {
    "project": "harbor",
    "split": "holdout",
    "seed": 6421,
    "files": {
        "README.md": "# harbor\n\nArrival time estimates for cargo ships.\n",
        "src/eta/predict.py": (
            '"""Arrival estimates."""\n\n\ndef predict_eta(track, route, horizon_hours=36, step_minutes=10):\n'
            '    """Hours until arrival, or None when the ship is further than `horizon_hours` away."""\n'
            "    remaining = route.remaining_hours(track[-1], step_minutes)\n"
            "    return remaining if remaining <= horizon_hours else None\n"
        ),
        "src/tracks/split.py": "def split_tracks(points, gap_minutes):\n    raise NotImplementedError\n",
    },
    "knowledge": {
        "INDEX.md": index(
            "harbor",
            "Arrival time estimates from ship position reports.",
            [("datasets.md", "position reports and port calls"), ("experiments.md", "one entry per experiment")],
        ),
        "datasets.md": (
            "# Datasets\n\n## Position reports\n- **Current:** AIS messages for 2025, one file per week. "
            "[file:README.md]\n\n## Port calls\n- Arrival times from two ports. [file:README.md]\n"
        ),
        "experiments.md": "# Experiments\n\n## Arrival models\n- `hbr-tcn-*` networks. [file:README.md]\n",
    },
    "sessions": {
        "s1": {"provider": "codex", "parts": [["2026-07-02", "Load the position reports."]]},
        "s2": {
            "provider": "claude",
            "parts": [
                ["2026-07-15", "Write the track splitter."],
                ["2026-08-11", "Continue with the track splitter, some ships look wrong."],
            ],
        },
        "s3": {"provider": "codex", "parts": [["2026-07-29", "Look at libraries for the route graph."]]},
        "s4": {"provider": "claude", "parts": [["2026-08-20", "Check licences before we share the code."]]},
        "s5": {"provider": "codex", "parts": [["2026-09-08", "Build the route graph."]]},
        "s6": {"provider": "claude", "parts": [["2026-09-22", "Define the seasonal splits."]]},
        "s7": {"provider": "codex", "parts": [["2026-10-06", "Train the arrival models."]]},
        "s8": {"provider": "claude", "parts": [["2026-10-21", "Score hbr-tcn-4."]]},
        "s9": {"provider": "codex", "parts": [["2026-11-04", "Clean the port calls."]]},
        "s10": {"provider": "claude", "parts": [["2026-11-18", "Draft the poster."]]},
    },
    "facts": [
        fact(
            "gap-old",
            "s2",
            "SETTINGS",
            "AGENT",
            "I set the AIS gap limit for splitting tracks to 15 minutes.",
            "AIS gap limit for splitting tracks: 15 minutes",
            ["tracks to 15 minutes", "tracks: 15 minutes"],
        ),
        fact(
            "gap-new",
            "s2",
            "DECISIONS",
            "USER",
            "Make the gap limit 40 minutes, with 15 the ships at anchor fall apart into pieces.",
            "Gap limit is now 40 minutes; 15 cut ships at anchor into pieces",
            ["gap limit 40 minutes", "now 40 minutes"],
            part=2,
        ),
        fact(
            "router-two",
            "s3",
            "STATE",
            "AGENT",
            "Two libraries are left for the route graph: seagraph and lanewalk. lanewalk is the faster one.",
            "Candidates left for the route graph: seagraph and lanewalk; lanewalk is faster",
            ["seagraph and lanewalk"],
        ),
        fact(
            "router-licence",
            "s4",
            "FAILED",
            "AGENT",
            "lanewalk is out: its licence forbids passing the code on to the ports.",
            "lanewalk ruled out, its licence forbids passing the code on to the ports",
            ["lanewalk is out", "lanewalk ruled out"],
        ),
        fact(
            "router-pick",
            "s5",
            "DECISIONS",
            "USER",
            "Then we take seagraph for the route graph.",
            "seagraph selected for the route graph",
            ["take seagraph for", "seagraph selected"],
        ),
        fact(
            "eta-summer",
            "s8",
            "RESULTS",
            "AGENT",
            "hbr-tcn-4 is off by 23 minutes on average on the summer split.",
            "Mean arrival error of hbr-tcn-4 on the summer split: 23 minutes",
            ["off by 23 minutes", "split: 23 minutes"],
        ),
        fact(
            "eta-autumn",
            "s8",
            "RESULTS",
            "AGENT",
            "hbr-tcn-4 is off by 27 minutes on average on the autumn split.",
            "Mean arrival error of hbr-tcn-4 on the autumn split: 27 minutes",
            ["off by 27 minutes", "split: 27 minutes"],
        ),
        fact(
            "split-winter",
            "s6",
            "DATA",
            "AGENT",
            "The winter split has 1,310 port calls.",
            "Winter split: 1,310 port calls",
            ["1,310 port calls"],
        ),
    ],
    "pools": {
        "lane": ["northern lane", "coastal lane", "strait lane"],
        "script": ["read_ais.py", "match_calls.py", "plot_lanes.py", "drop_dupes.py"],
        "model": ["hbr-tcn-1", "hbr-tcn-2", "hbr-lin-3", "hbr-lin-5"],
        "ship": ["tankers", "bulk carriers", "container ships", "ferries"],
    },
    "filler": [
        ["RESULTS", "{model} trained for <3-80> epochs on the {ship}, loss 0.<100-900>"],
        ["CHANGES", "`{script}` reads week <1-52> in <2-55> seconds"],
        ["SETTINGS", "Speed limit for {ship} in the {lane} is <8-24> knots in job <1000-9999>"],
        ["FAILED", "`{script}` dropped <10-990> rows of week <1-52> with bad times"],
        ["DATA", "Week <1-52> has <1000-9900> messages from {ship}"],
        ["RESULTS", "The {lane} carries <2-60>% of the {ship} in week <1-52>"],
        ["STATE", "Map <1-70> of the {lane} is ready for the poster"],
        ["OPEN", "Unclear why {ship} slow down in week <1-52> of the {lane}"],
    ],
}

WORLDS = {w["project"]: w for w in (TIDEPOOL, GLACIER, ORCHARD, HARBOR)}


def file_fact(project, fid):
    """Where a `file:PATH#TEXT` fact stands: the one line of that project file that contains TEXT."""
    path, _, needle = fid.removeprefix("file:").partition("#")
    lines = WORLDS[project]["files"][path].split("\n")
    hits = [n for n, line in enumerate(lines, 1) if needle in line]
    if not needle or len(hits) != 1:
        raise ValueError(f"{fid}: {len(hits)} lines")
    return {"path": path, "line": hits[0], "text": lines[hits[0] - 1]}


def world(project):
    """The specification the builder gets: no split name, so nothing in the home says what it is for."""
    return {k: v for k, v in WORLDS[project].items() if k != "split"}
