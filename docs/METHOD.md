# How KeySure evaluates timing

## What the model sees

Capture runs in the active prompt field. Temporary key tokens pair presses with releases. The shared password is handled by a different field. Each completed prompt produces two arrays in seconds.

- **Dwell** is the time from pressing a key to releasing the same key. Valid holds are positive and at most two seconds.
- **Flight** is the time from releasing the immediately preceding key in press order to pressing the next key. Overlaps and gaps outside (0, 1] seconds are omitted. The app does not reuse an older release when keys overlap.

The strict v4 protocol requires one valid dwell per prompt character and at least five valid flights. Corrections, pasted content, unfinished captures and missing releases require a retry. This quality gate can exclude people who overlap many keystrokes. Earlier protocols are kept separate because the timing definition changed.

## Modeling and decisions

For each array the model computes the mean, median, population standard deviation, first quartile and third quartile. This produces ten coordinates per attempt. The per-user prototype is the coordinate-wise median across enrollment attempts pooled across prompts. Each coordinate is scaled by the cohort population standard deviation with a 0.5 ms floor.

For selected coordinates J the score is the negative root mean squared standardized distance.

~~~text
score(x, p) = -sqrt(mean(((x[j] - p[j]) / scale[j])² for j in J))
~~~

Higher is closer. A desktop match requires a verified shared password, at least two trained profiles, current calibration, a unique winning score and a score strictly above the threshold. A training set signature helps detect file changes at startup and password verification. It is a consistency check, not tamper protection.

## Separating calibration and evaluation

1. For each prompt and repetition, hold out that slot across profiles. Fit prototypes and scales using the other attempts only. With unequal repetition counts the matched folds cover the common minimum per prompt. Additional files can contribute to fitting.
2. For each trial record the own-profile score and the largest other-profile score. Set the cutoff to the descending rival score at zero-based index floor(0.05 × N). Strict comparison makes ties conservative.
3. Fit the final prototypes and scales on all enrollment attempts. Freeze each feature set's cutoff. Use only separately collected holdouts for the next evaluation. The code rejects duplicate holdouts and exact copies of enrollment timings, even after renaming.
4. Report the results for dwell, flight and both. The UI cannot establish that a human actually waited between sessions. Schedule a later sitting and document the interval separately.

**Top-1** counts the highest ranked profile before thresholding. Exact ties in the ranking table use input order. **Correct access** requires the real profile to strictly beat every rival and clear the cutoff. **Rival FAR** is the fraction where any other enrolled profile beats the cutoff, even if the correct profile scores higher. **FRR** is the fraction where the own score fails the cutoff. These two events can overlap. Neither measures the rejection rate of people absent from the training set.

The ROC chart sweeps the threshold over holdout scores. EER is the mean of the two error rates at the closest observed crossing. These descriptive metrics never select the live cutoff. Do not tune on the final holdout.

## Where to read the code

| File under project_files | Purpose |
| --- | --- |
| gui_app.py | Consent-based desktop workflow, prompts, session state and local reports |
| keystroke_capture.py and training_protocol.py | Timing extraction, sample eligibility and version separation |
| keystroke_model.py and build_profile.py | Attempt vector and pooled prototypes |
| multi_user.py | Password verification, calibration folds and threshold selection |
| fresh_session_experiment.py | Frozen-threshold evaluation and feature comparison |
| full_validation.py | ROC, EER, PNG writer and a separate historical Gaussian sanity check |
| authenticate.py | Desktop prototype score adapter and standalone Gaussian baseline |
| lab.py and dashboard.html | Reproducible simulation and self-contained report generation |

The historical Gaussian checks in the test output are separate from the benchmark in the README. The access model uses standardized distances rather than Gaussian probabilities.

## Data handling

Use a fresh writable project copy. Keep personal files outside version control. The dashboard substitutes sequential labels for participant names, but scores remain sensitive. CSV, JSON and logs may contain aliases. Do not share them without explicit consent. For a full study reset, close the app and archive the entire strict_v4 directory to a private location before starting a new study. Account for copies of exported reports separately.

A real study should separate enrollment, calibration and final test sessions, recruit consenting unseen participants, measure failure-to-enroll and retry rates, and report per-participant results and uncertainty. Compare different keyboards and days. The demo does not evaluate replay resistance, continuous monitoring or device security.
