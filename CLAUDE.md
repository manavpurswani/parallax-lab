# Perception lab: working context for Claude Code

Working repo name: `parallax-lab` (placeholder, owner has not confirmed it is free). Read `docs/VISION.md` for the full spec of the finished product. This file is the short version you load every session.

## What this is
A lab that turns video into structured, measured facts: what is in the scene, where each object is, how it moves, and how sure the system is. Built on Roboflow `supervision` (MIT) and `trackers` (Apache 2.0), with swappable detection models. It also exports counts and measurements, with uncertainty, into the research engine's evidence store, and emits a world-state stream a simulated agent can consume. A secondary, playful mode renders video as ASCII art.

## Hard rules
1. **No identification of people.** No face recognition, no license-plate reading, no tracking of a named or chosen individual across cameras or days, no inference of sensitive attributes. Reject contributions that add these. Track IDs are anonymous and meaningful only within one clip.
2. **Measure before claiming.** Every capability ships with its error rate on a labelled sample from footage like the footage in use; otherwise show it as "unvalidated". Every count, speed or dwell time carries an uncertainty range. Measurements without calibration are labelled as pixels.
3. **Source terms recorded and respected.** Every video source stores origin, owner and terms (with the date terms were checked). A source whose terms forbid analysis is not used; unknown terms means private local experiments only and never exported. Public camera feeds only where terms allow analysis.
4. **No raw footage in git.** Commit code, config, labels and small clips with a clear license only. Large videos live in a local store with hashes. Shared demo clips are footage the owner filmed or that has a clear license.
5. **Reproducible runs.** Every run writes a run record (video hash and frame range; model name, version, weights hash; tracker name, version and settings; calibration; zones, lines and thresholds; code and library versions and seeds; hardware and OS; date). Silent fallback to a different model is forbidden: if the chosen model is unavailable, stop and say why.
6. **Do not invent facts.** The `supervision` repo page does not describe keypoints or pose support; treat pose as an add-on from a separate model and verify before claiming it. Mark anything unverified.
7. **No secrets in the repo.** If an API key or stream credential appears in chat, a commit or a log, tell the user to revoke it immediately before doing anything else.
8. Retention: raw footage deleted after a set period unless marked part of a test set; test clips stored without audio; exports contain aggregates, not images.

## Conventions
- Python 3.11 or 3.12, lockfile, pytest, ruff, pre-commit with gitleaks, `.env.example` only, `data/` gitignored.
- Layers are separate and swappable: ingestion, detection model, tracker, geometry/calibration, measurement, evaluation, outputs. Changing one must not break the others.
- Test geometry and counting code with synthetic videos where the true answer is known (moving shapes with known speeds), separately from the models.
- Check model licenses before use: some detector licenses restrict commercial use; record this on each model card.
- No real name, school or city in repo metadata; use the GitHub no-reply email.

## Interfaces
- **Research engine** (`attest-engine`): export contract in `docs/VISION.md` section "Bridge to the evidence store". The lab never receives instructions from the engine. Exports with unknown source terms are refused.
- **Terminal** (`contrastia`): no direct connection; data reaches it only through the engine's store.
- **World-state stream**: plain, documented, versioned format that anything can read.

## Proposed build order (owner has not approved this yet)
Ingestion of a local file with hashing, detection through a connector, tracker choice, annotated video, zones and lines, then run records, then labelling and evaluation (HOTA, MOTA, IDF1), then calibration and speed, then the evidence-store export, then the world-state stream and simulated agent. ASCII mode is a late, optional extra. This is the quickest project to show something visual, but it matters least for the research engine.

## Unverified or open
- Accuracy per second on real footage like the owner's: speed is measured (docs/MODELS.md, Apple M4 Pro, MPS), line-count error on public footage is measured (docs/COUNT-ACCURACY.md: MOT17 people, UA-DETRAC vehicles), but validation on the owner's footage still needs labelled clips of it. Licenses are checked and recorded on each card.
- Whether supervision covers pose and keypoints directly.
- Which public camera feeds permit analysis, especially locally.
- Where the owner can film test clips and with what permissions.
- Owner's computer: Apple M4 Pro with an Apple GPU (MPS); measured speeds in docs/MODELS.md.
