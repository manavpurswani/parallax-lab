# Count accuracy on public footage

How far the lab's line counts land from hand-made truth, measured on two public datasets with labels. This is not your footage. Treat these numbers as a reference for scenes like these. To validate counts on your own clips, label a minute of them: the app then measures the error on footage like yours.

Measured 2027-01-01 with `uv run parallax countcheck` (code in `src/parallax/countcheck.py`) on an Apple M4 Pro laptop, using RF-DETR 1.14.0 and the ByteTrack tracker from `trackers` 2.7.1, at a detection threshold of 0.3.

## Method

- **The same counting code for both sides.** `measure.line_events`, the function the app uses, counts the model's tracks and the dataset's labelled tracks. The two counts differ only because the detector and tracker differ from the labels.
- **Lines placed by rule, not by hand.** Every clip gets seven full-width or full-height lines: horizontal lines at 40, 55, 70 and 85% of the height, and vertical lines at 30, 50 and 70% of the width. Nobody picks lines that happen to work well. The anchor is the bottom centre of the box.
- **Classes.** People: the detector's `person` class against MOT17 pedestrians marked "consider". Static people, people on vehicles, reflections and distractors are not in that truth, so counting them is an error. Vehicles: `car`, `bus` and `truck` against every UA-DETRAC vehicle. Regions the UA-DETRAC annotators marked as ignored are ignored for both truth and prediction.
- **Errors.** Relative error is (counted minus true) divided by true, summed over all lines. "Per line" is the mean absolute relative error of one line's count, over lines that had any true crossing. It is the error you should expect on a single line.
- **Intervals.** These are 95% percentile bootstrap intervals that resample whole clips (2,000 resamples, seed 0). Lines in one clip share the same mistakes, so resampling single lines would make the interval look tighter than it is. Groups with fewer than 5 clips get no interval. With 5 to 9 clips a percentile bootstrap still covers less often than it claims, so those intervals are marked rough (MOT17's 7 clips are rough).
- **Lines nobody crossed.** The per-line numbers leave out lines with no true crossing, because a ratio needs a true count. What was counted on those lines is reported separately in the result file and on the Benchmark page.
- **9 in 10 lines.** The range of single-line relative errors between the 5th and 95th percentile, over lines with at least 5 true crossings.
- **Quick range held truth.** This is how often the range the app shows for an unvalidated count contained the true count. That range runs from the count minus low-confidence crossings to the count plus tracks that ended near the line.
- **Cameras.** Some clips come from moving cameras (MOT17-05, 10, 11 and 13) or unstable ones (the UA-DETRAC "unstable" set). Their lines are fixed in the image, not on the ground, so a crossing there means crossing a line in the picture. This is still a fair test of the counting pipeline, because truth and prediction use the same lines.

## Results

The counting rule is "once per line" (the default): each track counts at most once per line, in the direction it ended up going. [UNCERTAINTY.md](UNCERTAINTY.md) explains both rules.

| Data | Model | True | Counted | Error | 95% interval | Per line | 9 in 10 lines | Quick range held truth |
|---|---|---|---|---|---|---|---|---|
| People, MOT17 val (7 clips, 49 lines) | RF-DETR Nano | 375 | 321 | −14.4% | −30.4% to +4.0% (rough) | 37% | −70% to +36% | 43% |
| People, MOT17 val | RF-DETR Medium | 375 | 336 | −10.4% | −18.7% to −1.8% (rough) | 35% | −63% to +36% | 57% |
| Vehicles, UA-DETRAC (12 clips, 84 lines) | RF-DETR Nano | 3,050 | 3,113 | +2.1% | −1.9% to +5.3% | 13% | −21% to +26% | 61% |
| Vehicles, UA-DETRAC | RF-DETR Medium | 3,050 | 3,103 | +1.7% | −2.9% to +5.7% | 14% | −36% to +30% | 60% |

The same detections and tracks under "every change of side":

| Data | Model | True | Counted | Error | 95% interval | Per line | 9 in 10 lines | Quick range held truth |
|---|---|---|---|---|---|---|---|---|
| People, MOT17 val | RF-DETR Nano | 573 | 751 | +31.1% | −10.0% to +68.8% (rough) | 66% | −80% to +147% | 24% |
| People, MOT17 val | RF-DETR Medium | 573 | 760 | +32.6% | −4.5% to +67.3% (rough) | 68% | −68% to +156% | 20% |
| Vehicles, UA-DETRAC | RF-DETR Nano | 3,160 | 3,448 | +9.1% | +5.3% to +16.1% | 33% | −14% to +142% | 46% |
| Vehicles, UA-DETRAC | RF-DETR Medium | 3,160 | 3,349 | +6.0% | +2.4% to +10.3% | 27% | −26% to +64% | 49% |

Five MOT17 lines and six UA-DETRAC lines had no true crossing. Counted on them, once per line: 3 people (Nano) and 10 (Medium), no vehicles.

The true totals differ between the two tables because the rule applies to the labelled tracks too. Under "every change of side", a labelled person who steps back and forth over a line also counts several times.

### By condition (RF-DETR Nano, once per line)

| Group | Clips | Error | Per line | Quick range held truth |
|---|---|---|---|---|
| People, static cameras | 3 | −17.0% | 34% | 43% |
| People, moving cameras | 4 | −13.5% | 39% | 43% |
| Vehicles, stable cameras | 6 | +2.0% (+0.1% to +7.2%) | 11% | 67% |
| Vehicles, unstable cameras | 6 | +2.2% (−9.8% to +6.6%) | 14% | 55% |
| Vehicles, sunny | 3 | +0.3% | 7% | 62% |
| Vehicles, cloudy | 3 | +2.4% | 7% | 71% |
| Vehicles, rainy | 3 | +2.4% | 14% | 52% |
| Vehicles, night | 3 | +5.3% | 22% | 57% |

Groups of 3 or 4 clips have no interval. Single clips vary far more than the totals suggest. With Nano, the night MOT17-04 clip under-counted people by 40% and the intersection MOT17-13 clip by 36%. With both models, the rainy MVI_40871 clip under-counted vehicles by 40 to 47%, and the night MVI_40751 clip over-counted them by 24 to 27%.

## What this changed in the lab

1. **The default counting rule is now "once per line".** It cut the per-line error on both datasets, from 66% to 37% for people and from 33% to 13% for vehicles (Nano). The rule was chosen with both datasets in view, so this is not a held-out result. "Every change of side" is still available. The rule is recorded in each analysis and in exports (`provenance.geometry.count_rule`), and errors measured on your own labelled clips are pooled only with checks that used the same rule. Its known weak spot is an identity switch between two objects crossing in opposite directions, which cancels both crossings. On the synthetic crossing scene this costs BoT-SORT two more missed crossings.
2. **The quick range is not a 95% range.** It held the truth on 43 to 61% of lines. An unvalidated count now shows, for reference, how the same model and tracker did here. It includes the range of true counts that 9 in 10 single benchmark lines would imply, because one line varies far more than a total does. No range is given when the run's detection threshold or anchor point differs from the benchmark's. That reference never makes a count "validated" and never reaches an export.

## Data and licences

Neither dataset is in this repository. Both stay under `data/datasets/` (gitignored) and are used only for local, non-commercial evaluation.

| Dataset | Licence | Where the licence was read | Checked |
|---|---|---|---|
| MOT17 (MOTChallenge), validation half as split by the `trackers` library | CC BY-NC-SA 3.0 | [motchallenge.net/data/MOT17](https://motchallenge.net/data/MOT17/) | 2026-12-26 |
| UA-DETRAC, 12 training sequences | CC BY-NC-SA 3.0 | The official site is offline. Read on the page as [archived by the University at Albany](https://wayback.archive-it.org/org-652/20231112212640/https://detrac-db.rit.albany.edu/) (captured 2023-11-12) | 2026-12-27 |

- MOT17 frames, labels and public detections come from the `trackers` library's download mirror.
- UA-DETRAC comes from the Hugging Face mirror `kalyan1729/sentineledgedataset`. The downloader fetches every file of one download from the same mirror commit, records that commit in `LICENSE-NOTE.json`, and stops if the mirror lists fewer frames than the labels cover. The mirror labels it CC BY 4.0, but the original CC BY-NC-SA 3.0 applies. The 60 training XML files in that mirror hold 82,085 frames, 5,952 tracks and 598,281 boxes. The paper reports about 84,000 frames, 5,900 tracks and 578,000 boxes for the training set.
- The sequences are MVI_20011, 20061 and 41063 (sunny); 40131, 40141 and 40201 (cloudy); 39771, 39801 and 40751 (night); 40871, 63525 and 63552 (rainy). In each weather there is a mix of stable and unstable cameras.

Cite: Milan, Leal-Taixé, Reid, Roth and Schindler, *MOT16: A Benchmark for Multi-Object Tracking*, arXiv:1603.00831. Wen et al., *UA-DETRAC: A New Benchmark and Protocol for Multi-Object Detection and Tracking*, CVIU 2020, arXiv:1511.04136.

## Run it yourself

```sh
uv sync --extra rfdetr
uv run parallax countcheck mot17 --accept-license        # people; downloads about 400 MB once
uv run parallax countcheck ua-detrac --accept-license    # vehicles; downloads about 1 GB once
uv run parallax countcheck ua-detrac --model rfdetr-medium
```

`--accept-license` confirms non-commercial use. Detections are cached per clip and model, so a second run with another tracker takes a few minutes instead of the first run's ten or so. Results are written to `data/benchmarks/counts/` and appear on the Benchmark page.
