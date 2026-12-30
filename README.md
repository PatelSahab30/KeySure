# KeySure · Typing rhythm lab

[![Desktop and model checks](https://github.com/PatelSahab30/KeySure/actions/workflows/tests.yml/badge.svg)](https://github.com/PatelSahab30/KeySure/actions/workflows/tests.yml)

**Can a model rank the right typist first and still reject them?** KeySure is a Python desktop experiment in behavioral biometrics. It learns from key hold times and gaps between keys. An offline dashboard lets you move the acceptance threshold and see what changes.

[Download the project](https://github.com/PatelSahab30/KeySure/archive/refs/heads/main.zip) · [Method and evaluation](docs/METHOD.md) · [Benchmark data](docs/benchmark.json)

![KeySure threshold lab showing four simulated profiles, a score histogram and a confusion matrix](docs/preview.png)

## Try it in a minute

1. Download and extract the ZIP. Double-click **demo.bat** on Windows, or open **docs/demo.html** in a modern browser. No installation or account is needed.
2. Switch from **Dwell only** to **Combined**. Compare the diagonal of the confusion matrix.
3. Move the threshold to the right. Watch genuine rejection increase even though the ranking stays the same. Reset to the calibration cutoff.
4. Scroll to **Try your own rhythm** and type the displayed line with a physical keyboard. The trace stays in the tab and is independent of the simulated profiles.

## Run the desktop experiment

Use Python 3.10+ with Tcl/Tk. All runtime dependencies are in the Python standard library. On Windows, extract to a writable folder and double-click **run_project.bat**. From the project root you can also run

~~~sh
python project_files/test_install.py
python project_files/run_project.py
~~~

| Step | Action |
| --- | --- |
| Access & password | Create a unique demo password of at least eight characters. |
| Enrollment | With consent, add two or more aliases. Each person types three lowercase prompts five times each. Release the final key before pressing Enter. A correction or paste requires a new sample. |
| Calibration | Validate the trained profiles. Review the confusion matrix and the measured error rates. |
| Access & password | Verify the shared password. Type the displayed prompt once. The app ranks the profiles and checks the winner against the calibrated cutoff. |
| Session test | In a later sitting, collect two new attempts per prompt per person. Run feature comparison to generate the interactive report, JSON, CSV and ROC plots. |

All participants use the same prompt pool. Text is checked transiently for a complete capture. The model receives timing statistics only. This is a **prompt-controlled** experiment. It does not establish that the model works on arbitrary text.

## Reference experiment

Four fictional typists, 60 enrollment attempts, 48 independent simulated holdouts with session shifts, seed 22026. Each feature set has its own threshold chosen on enrollment folds only.

| Features | Ranked first | Correctly accepted | Rival FAR | Genuine FRR | ROC AUC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hold time | 25/48 | 6/48 | 8.3% | 87.5% | 0.504 |
| Flight time | 27/48 | 1/48 | 4.2% | 97.9% | 0.547 |
| Both | 36/48 | 34/48 | 18.8% | 25.0% | 0.818 |

The combined model ranked the right profile first 36 times. Two of these winners fell below the cutoff. The strongest rival passed in 9 of 48 trials, above the 5% calibration target. One simulated profile ranked first on only 3 of 12 trials. Aggregate accuracy hides that imbalance.

These numbers describe the synthetic generator and the evaluation pipeline. They do not establish human accuracy, unknown-user rejection or deployment readiness. [Read the protocol and limitations](docs/METHOD.md).

## Reproduce and test

~~~sh
python -m unittest discover -s project_files -v
python project_files/lab.py --output build
node docs/check-demo.cjs build/demo.html
~~~

Run the tests from a desktop session with Tk available. Node is only used by the optional dashboard checks. The generator creates temporary fictional attempts, fits the models, and exports an offline report and summary. No participant data is required.

## Architecture

~~~mermaid
flowchart LR
    A[Focused Tk input] --> B[Prompt quality gate]
    B --> C[Hold and flight arrays]
    C --> D[Enrollment]
    D --> E[Median prototypes and shared scales]
    D --> F[Fold calibration]
    E --> G[Rank and threshold]
    F --> G
    C --> H[Later holdouts]
    H --> I[Feature comparison]
    E --> I
    F --> I
    I --> J[Offline dashboard and exports]
~~~

## Privacy and scope

KeySure is a research prototype. Its shared password protects a demo workflow. It does not lock the computer or encrypt files. Use aliases, obtain consent and avoid real passwords. Enrollment and holdout files contain timing arrays and metadata. The app also stores profile names, a salted password hash, access logs and evaluation outputs locally under **project_files/app_data/strict_v4/**. Anyone with filesystem access may read or alter them.

Keep that folder private. Git ignores it. Never upload your working folder as a ZIP after enrollment. Deleting a profile does not erase previously exported reports or historical log entries. See the [data handling guide](docs/METHOD.md#data-handling).

## Background

Developed from a VIT Chennai team coursework project on keystroke biometrics. This portfolio edition extends the Tkinter implementation with strict capture checks, pooled scoring across sessions, a repeatable benchmark, an offline interactive report and automated regression tests. The position-specific experiment uses a different feature definition and is outside this release.
