# How the lab puts ranges on its numbers

Every count, stay and speed comes with a low and a high value. This page says exactly where they come from, so you can judge how far to trust them. Nothing here is a statistical confidence interval: the ranges are plain bounds built from errors the lab measured or can see.

## Status labels

| Status | Meaning |
|---|---|
| Validated on this clip | Labels cover the analysed frames, so the lab counted the true crossings and reports the true total next to its own |
| Validated on other clips | No labels here, but the same model and tracker were checked against labels on other clips. Their measured error widens the range |
| Unvalidated | Nobody has measured this setup's error. The number is shown, but never exported |

## Line counts

For each line and each bucket, the count is the number of tracks whose anchor point (bottom centre of the box, or the centre) moved from one side of the drawn segment to the other.

There are two counting rules, chosen per analysis:

- **Once per line** (the default): each track counts at most once per line, in the direction it ended up going. A box that wobbles on the line counts once, and an object that crosses and comes back counts zero.
- **Every change of side**: every crossing counts, including jitter back and forth.

On public footage with known counts, once per line cut the error of a single line's count from 66% to 37% (people, MOT17) and from 33% to 13% (vehicles, UA-DETRAC). Its weak spot is an identity switch between two objects crossing in opposite directions: their movements cancel. On the synthetic crossing scene, BoT-SORT counts 5 of 8 with this rule and 7 of 8 with every change of side. The numbers are in [COUNT-ACCURACY.md](COUNT-ACCURACY.md). Errors measured on your own labelled clips are pooled only with checks that used the same rule.

- **Low**: the count minus crossings made by low-confidence tracks (mean detection score under 0.5). Those are the crossings most likely to be false.
- **High**: the count. At the clip level the high end also adds tracks that started or ended within 30 pixels of the line without crossing it, away from the frame edges. A track that dies next to a line is the most common way to miss a crossing.
- **Measured error**: when other labelled clips exist for the same model and tracker, their relative count errors (minimum and maximum of predicted / true minus 1) widen both ends: low becomes at most count / (1 + worst overcount), high at least count / (1 + worst undercount).

When the true total falls outside the range, the interface says so in red. That is the lab telling you its error model is too optimistic for this footage.

The quick range (low-confidence crossings and near-line track ends, before any measured error) is not a 95% range. On public footage it held the true count on only 43% to 61% of lines, so an unvalidated count also shows, for reference, how the same model and tracker did on that public footage, with the range of true counts that 9 in 10 single benchmark lines would imply (none when the detection threshold or anchor differs from the benchmark's). That reference never turns a count into a validated one, and never reaches an export.

## Occupancy of a zone

Occupancy is how many objects of a class are inside a zone, averaged over each bucket and weighted by time: every frame counts for the time until the next frame, capped at two frame periods so a dropped-frame gap is not filled in (the gap is flagged instead).

The range comes from labelled frames. On every labelled frame the lab compares objects inside (predicted) with objects inside (labelled) and keeps the error, predicted minus true. The bucket's range is its mean minus the measured bias, plus or minus two standard deviations of that per-frame error. The spread is not divided by the number of frames in the bucket, because errors persist across neighbouring frames (a missed person stays missed for a while), so they do not average out the way independent errors would. That makes the range wide on purpose.

With labels on this clip the status is "validated". Without them, the clip borrows the error pooled from other labelled clips analysed with the same model and tracker ("validated elsewhere", with their conditions). With neither, occupancy is "unvalidated" and is left out of exports.

Exports carry occupancy only. How long any one object stayed (below) stays in the lab.

## Stays in a zone

A stay starts on the first frame a track's anchor point is inside the zone and ends on the last. The range is plus or minus one frame at each end, because the true moment of entry lies between two frames. Stays cut off by the start or end of the clip, or by a track that was lost inside the zone, are marked as partial and left out of the mean.

## Speeds

Speed is the median of distances travelled over about 0.2 seconds (fps / 5 frames), which smooths box jitter.

- Without a calibration, or with a calibration whose known-distance check failed, speeds are in **pixels per second** and labelled that way. They are never converted to metres by guesswork.
- **Jitter**: the interquartile range of the per-step speeds divided by the square root of the number of steps is added on both sides of the median.
- **Calibration sensitivity**: the four calibration points are moved by up to 3 pixels at random 20 times. The spread of the resulting medians widens the range further.
- On the synthetic scenes the generator knows every true speed, and the lab reports its error against them.

## Conditions

At ingestion the lab flags dark footage (mean brightness under 50), blur (median Laplacian variance under 30), heavy compression (under 0.02 bits per pixel) and dropped frames (gaps in the timestamps). Exports say when the clip's conditions differ from those of the footage the error was measured on, for example a night clip with an error measured in daylight.

## What the ranges do not cover

- Objects the model never detects at all and that never come near a line (they leave no trace to widen the range). Labelling a segment is the only way to find those.
- Systematic errors of a calibration that passed its check by luck. Check with a distance you did not use to calibrate.
- Footage unlike anything labelled. The status label and the condition flags are the warning.
