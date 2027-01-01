"""Count accuracy on public footage with ground truth: how far the lab's line counts are from the truth.

The same counting code the app uses (measure.line_events) runs twice per sequence: on the
tracks the chosen model and tracker produce, and on the dataset's ground-truth tracks. Each
(sequence, line) pair gives a predicted and a true count. Lines are placed by rule, not by
hand, so nobody can pick lines that flatter the result: horizontal lines at 40, 55, 70 and 85
percent of the height and vertical lines at 30, 50 and 70 percent of the width, each across
the whole frame.

Datasets (both stay in data/, gitignored, never committed or redistributed):
- MOT17 validation half (people). CC BY-NC-SA 3.0, motchallenge.net/data/MOT17, checked
  2026-12-26. Frames, annotations and public detections from the `trackers` library mirror.
  Truth = pedestrians marked "consider" (class 1). Static people, people on vehicles,
  reflections and distractors are not in the truth, so counting them is an error.
- UA-DETRAC training set (vehicles, 12 sequences chosen to cover day, night, rain and cloud,
  stable and unstable cameras). CC BY-NC-SA 3.0, stated on the archived official page
  (detrac-db.rit.albany.edu, archived by the University at Albany through Archive-It on
  2023-11-12; the live site is offline), checked 2026-12-27. Downloaded from a Hugging Face
  mirror; the mirror labels it CC BY 4.0, but the original licence is the one that applies.
  Regions the annotators marked as ignored are ignored for both truth and prediction.

Intervals are 95% bootstrap intervals that resample whole sequences, because lines in the
same sequence share the same errors. With 7 or 12 sequences they are wide, and they say so.
"""

from __future__ import annotations

import configparser
import json
import math
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from . import paths
from .geometry import Line, anchor_point
from .measure import COUNT_RULES, LOW_CONF, _tracks_by_id, line_events, near_line_track_ends
from .util import now_iso, read_json, write_json

FORMAT = "parallax.countcheck"
VERSION = 1
H_LINES = (0.40, 0.55, 0.70, 0.85)
V_LINES = (0.30, 0.50, 0.70)
DETECTION_FLOOR = 0.05
BOOTSTRAP_REPS = 2000
MIN_SEQUENCES_FOR_INTERVAL = 5  # resampling 3 or 4 clips gives intervals that look precise and are not
ROUGH_BELOW_SEQUENCES = 10  # a percentile bootstrap over 5 to 9 clusters under-covers: label it rough
MIN_TRUE_FOR_LINE_ERROR = 5

LICENSES = {
    "mot17": {"dataset": "MOT17 (MOTChallenge), validation half", "license": "CC BY-NC-SA 3.0",
              "url": "https://motchallenge.net/data/MOT17/", "checked": "2026-12-26",
              "citation": "Milan, Leal-Taixe, Reid, Roth, Schindler. MOT16: A Benchmark for Multi-Object Tracking. "
                          "arXiv:1603.00831"},
    "ua-detrac": {"dataset": "UA-DETRAC, training set (12 sequences)", "license": "CC BY-NC-SA 3.0",
                  "url": "https://wayback.archive-it.org/org-652/20231112212640/https://detrac-db.rit.albany.edu/",
                  "checked": "2026-12-27",
                  "notes": "Licence read on the official page as archived by the University at Albany (the live site "
                           "is offline). Files from the Hugging Face mirror kalyan1729/sentineledgedataset, which "
                           "labels them CC BY 4.0; the original CC BY-NC-SA 3.0 applies.",
                  "citation": "Wen et al. UA-DETRAC: A New Benchmark and Protocol for Multi-Object Detection and "
                              "Tracking. CVIU 2020. arXiv:1511.04136"},
}
DETRAC_SEQUENCES = ("MVI_20011", "MVI_20061", "MVI_41063", "MVI_40131", "MVI_40141", "MVI_40201", "MVI_39771",
                    "MVI_39801", "MVI_40751", "MVI_40871", "MVI_63525", "MVI_63552")
MOT17_CONDITIONS = {"02": "static camera, square", "04": "static camera, night, elevated",
                    "05": "moving platform, street", "09": "static camera, low angle", "10": "moving camera, night",
                    "11": "moving camera, mall", "13": "moving camera (bus), intersection"}
TARGET_CLASSES = {"mot17": ("person",), "ua-detrac": ("car", "bus", "truck")}


# ---------- datasets ----------

def _root(name: str) -> Path:
    return paths.datasets_dir() / name


def sequences(dataset: str) -> list[dict]:
    if dataset == "mot17":
        val = _root("mot17") / "mot17" / "val"
        out = []
        for d in sorted(val.glob("MOT17-*-FRCNN")):
            if not (d / "img1").is_dir() or not (d / "gt" / "gt.txt").exists():
                continue
            ini = configparser.ConfigParser()
            ini.read(d / "seqinfo.ini")
            seq = d.name.split("-")[1]
            out.append({"name": f"MOT17-{seq}", "dir": d, "fps": float(ini["Sequence"]["frameRate"]),
                        "width": int(ini["Sequence"]["imWidth"]), "height": int(ini["Sequence"]["imHeight"]),
                        "frames": sorted((d / "img1").glob("*.jpg")), "condition": MOT17_CONDITIONS.get(seq, ""),
                        "static_camera": seq in ("02", "04", "09")})
        return out
    if dataset == "ua-detrac":
        base = _root("ua-detrac")
        out = []
        for name in DETRAC_SEQUENCES:
            img, xml = base / "images" / name, base / "xml" / f"{name}.xml"
            if not img.is_dir() or not xml.exists():
                continue
            attr = ET.parse(xml).getroot().find("sequence_attribute").attrib
            frames = sorted(img.glob("img*.jpg"))
            out.append({"name": name, "dir": img, "xml": xml, "fps": 25.0, "width": 960, "height": 540,
                        "frames": frames, "condition": f"{attr.get('sence_weather')}, camera {attr.get('camera_state')}",
                        "static_camera": attr.get("camera_state") == "stable"})
        return out
    raise ValueError(f"unknown dataset {dataset!r}; use mot17 or ua-detrac")


def _frame_no(p: Path) -> int:
    return int("".join(ch for ch in p.stem if ch.isdigit()))


def truth(dataset: str, seq: dict) -> tuple[list[dict], list[list[float]]]:
    """Ground-truth tracks in the lab's frame format, plus ignored regions as [x1, y1, x2, y2]."""
    fps = seq["fps"]
    by_frame: dict[int, list] = defaultdict(list)
    ignored: list[list[float]] = []
    if dataset == "mot17":
        raw = np.loadtxt(seq["dir"] / "gt" / "gt.txt", delimiter=",", ndmin=2)
        for r in raw:
            f, tid, x, y, w, h, consider, cls = int(r[0]), int(r[1]), *r[2:6], int(r[6]), int(r[7])
            if consider == 1 and cls == 1:
                by_frame[f].append([x, y, x + w, y + h, 1.0, 0, tid])
    else:
        root = ET.parse(seq["xml"]).getroot()
        ig = root.find("ignored_region")
        for b in (ig.findall("box") if ig is not None else []):
            x, y, w, h = (float(b.get(k)) for k in ("left", "top", "width", "height"))
            ignored.append([x, y, x + w, y + h])
        for fr in root.findall("frame"):
            f = int(fr.get("num"))
            for t in fr.iter("target"):
                b = t.find("box")
                x, y, w, h = (float(b.get(k)) for k in ("left", "top", "width", "height"))
                by_frame[f].append([x, y, x + w, y + h, 1.0, 0, int(t.get("id"))])
    frames = [{"f": _frame_no(p), "t": (_frame_no(p) - 1) / fps, "o": by_frame.get(_frame_no(p), [])}
              for p in seq["frames"]]
    return frames, ignored


def download_mot17_frames(accept_license: bool) -> dict:
    """MOT17 validation frames, annotations and detections (about 400 MB) from the `trackers` library mirror."""
    from . import benchmark

    if not accept_license:
        raise PermissionError("MOT17 is CC BY-NC-SA 3.0 (non-commercial). Confirm you accept the license to download it.")
    import trackers

    trackers.download_dataset(name="mot17", split="val", asset=["annotations", "detections", "frames"],
                              output=str(benchmark.root()), cache_dir=str(paths.cache_dir() / "trackers-datasets"))
    write_json(benchmark.root() / "LICENSE-NOTE.json", benchmark.LICENSE | {"downloaded_at": now_iso()})
    return {"sequences": [s["name"] for s in sequences("mot17")]}


DETRAC_MIRROR = "https://huggingface.co/datasets/kalyan1729/sentineledgedataset"
_DETRAC_IMG = "DETRAC/DETRAC-Images/DETRAC-Images"
_DETRAC_XML = "DETRAC/DETRAC-Train-Annotations-XML/DETRAC-Train-Annotations-XML"


_MAX_BYTES = 64 << 20


def _get(url: str, timeout: float = 60) -> tuple[bytes, str]:
    """GET from huggingface.co (the request starts there; Hugging Face may redirect file downloads to its CDN)."""
    import urllib.request

    if not url.startswith("https://huggingface.co/"):
        raise ValueError(f"refusing to fetch {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "parallax-lab"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - https, fixed starting host
        body = r.read(_MAX_BYTES + 1)
        if len(body) > _MAX_BYTES:
            raise ValueError(f"{url} is larger than {_MAX_BYTES >> 20} MB")
        return body, r.headers.get("Link", "")


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def mirror_revision() -> str:
    """The mirror's current commit, so every file of one download comes from the same, recorded revision."""
    body, _ = _get("https://huggingface.co/api/datasets/kalyan1729/sentineledgedataset")
    return json.loads(body)["sha"]


def _tree(path: str, revision: str = "main") -> list[str]:
    import re

    url, names = f"https://huggingface.co/api/datasets/kalyan1729/sentineledgedataset/tree/{revision}/{path}", []
    while url:
        body, link = _get(url)
        names += [x["path"].rsplit("/", 1)[-1] for x in json.loads(body) if x.get("type") == "file"]
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = m.group(1) if m else ""
    return names


def download_detrac(accept_license: bool, names=DETRAC_SEQUENCES, progress=None) -> dict:
    """The 12 UA-DETRAC training sequences used here (about 1 GB), from the Hugging Face mirror. Resumes."""
    import re
    from concurrent.futures import ThreadPoolExecutor

    if not accept_license:
        raise PermissionError("UA-DETRAC is CC BY-NC-SA 3.0 (non-commercial). Confirm you accept the license to download it.")
    progress = progress or (lambda p, m: None)
    base = _root("ua-detrac")
    (base / "xml").mkdir(parents=True, exist_ok=True)
    rev = mirror_revision()
    for k, name in enumerate(names):
        if name not in DETRAC_SEQUENCES:
            raise ValueError(f"unknown sequence {name}")
        xml = base / "xml" / f"{name}.xml"
        if not xml.exists():
            _write_atomic(xml, _get(f"{DETRAC_MIRROR}/resolve/{rev}/{_DETRAC_XML}/{name}.xml")[0])
        last = max(int(f.get("num")) for f in ET.parse(xml).getroot().findall("frame"))
        folder = base / "images" / name
        folder.mkdir(parents=True, exist_ok=True)
        files = [f for f in _tree(f"{_DETRAC_IMG}/{name}", rev) if re.fullmatch(r"img\d{5}\.jpg", f)]
        if len(files) < last:
            raise RuntimeError(f"{name}: the mirror lists {len(files)} frames but the labels go to frame {last}")
        todo = [f for f in files if not (folder / f).exists()]

        def fetch(f, folder=folder, name=name):
            _write_atomic(folder / f, _get(f"{DETRAC_MIRROR}/resolve/{rev}/{_DETRAC_IMG}/{name}/{f}")[0])

        with ThreadPoolExecutor(8) as ex:
            list(ex.map(fetch, todo))
        progress((k + 1) / len(names), f"{name}: {len(files)} frames")
    write_json(base / "LICENSE-NOTE.json", LICENSES["ua-detrac"] | {"downloaded_at": now_iso(), "mirror": DETRAC_MIRROR,
                                                                    "mirror_revision": rev})
    return {"sequences": [s["name"] for s in sequences("ua-detrac")]}


# ---------- prediction ----------

def _cache(dataset: str, seq: str, det_info: dict) -> Path:
    weights = (det_info.get("weights_sha256") or "none")[:12]
    key = (f"{det_info['model_id']}-{det_info.get('version', '')}-r{det_info.get('connector_revision', 1)}"
           f"-w{weights}-f{DETECTION_FLOOR}")
    return paths.sub("cache", "countcheck", dataset, seq) / f"{key}.npz"


def detect_sequence(dataset: str, seq: dict, detector, progress=None) -> tuple[list[np.ndarray], float]:
    """Detections per frame (cached). Returns rows of x1 y1 x2 y2 score class, and frames per second including
    JPEG decoding (None when the cache was written on another device, because that speed is not this one's)."""
    info = detector.info()
    cache = _cache(dataset, seq["name"], info)
    if cache.exists():
        z = np.load(cache, allow_pickle=False)
        offs = np.concatenate([[0], np.cumsum(z["counts"])])
        same_device = "device" in z.files and str(z["device"]) == str(info.get("device"))
        return ([z["rows"][offs[i]:offs[i + 1]] for i in range(len(z["counts"]))],
                float(z["fps"]) if same_device else None)
    out = []
    t0 = time.perf_counter()
    for i, p in enumerate(seq["frames"]):
        img = cv2.imread(str(p))
        if img is None:
            raise RuntimeError(f"cannot read {p.name}")
        fd = detector.detect(img, threshold=DETECTION_FLOOR)
        rows = (np.concatenate([fd.xyxy, fd.score[:, None], fd.class_id[:, None].astype(np.float32)], axis=1)
                if len(fd.score) else np.zeros((0, 6), np.float32))
        out.append(rows.astype(np.float32))
        if progress and (i % 50 == 0):
            progress(i / len(seq["frames"]), f"{seq['name']}: frame {i + 1} of {len(seq['frames'])}")
    fps = len(out) / max(time.perf_counter() - t0, 1e-9)
    counts = np.array([len(r) for r in out], np.int32)
    tmp = cache.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, counts=counts, rows=np.concatenate(out) if out else np.zeros((0, 6), np.float32),
                        fps=np.array(fps), device=np.array(str(info.get("device"))))
    tmp.replace(cache)  # a crash mid-write never leaves a cache file that looks complete
    return out, fps


def track_sequence(seq: dict, dets: list[np.ndarray], class_names: list[str], targets, tracker_key: str,
                   threshold: float) -> list[dict]:
    from .tracking import Tracker

    keep = {i for i, n in enumerate(class_names) if n in targets}
    tracker = Tracker(tracker_key, {}, fps=seq["fps"])
    frames = []
    for p, rows in zip(seq["frames"], dets, strict=True):
        f = _frame_no(p)
        sel = rows[(rows[:, 4] >= threshold) & np.isin(rows[:, 5].astype(int), list(keep))] if len(rows) else rows
        frame = cv2.imread(str(p)) if tracker.uses_frame else None
        tr = tracker.update(sel[:, :4], sel[:, 4], sel[:, 5].astype(int), frame=frame, timestamp=(f - 1) / seq["fps"])
        objs = []
        for i in range(len(tr)):
            x1, y1, x2, y2 = (float(v) for v in tr.xyxy[i])
            conf = float(tr.confidence[i]) if tr.confidence is not None else 1.0
            objs.append([x1, y1, x2, y2, conf, 0, int(tr.tracker_id[i])])
        frames.append({"f": f, "t": (f - 1) / seq["fps"], "o": objs})
    return frames


# ---------- counting ----------

def lines_for(width: int, height: int) -> list[Line]:
    out = [Line(f"h{int(fy * 100)}", (0.0, fy * height), (float(width), fy * height)) for fy in H_LINES]
    out += [Line(f"v{int(fx * 100)}", (fx * width, 0.0), (fx * width, float(height))) for fx in V_LINES]
    return out


def _inside(p, boxes) -> bool:
    return any(b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3] for b in boxes)


def count_lines(frames: list[dict], lines: list[Line], ignored, anchor: str = "bottom_center",
                rule: str = "once_per_track") -> dict[str, dict]:
    """Crossings per line, dropping crossings that land in an ignored region. Also the app's own unvalidated
    range for each line: crossings by low-confidence tracks may be false, tracks ending beside the line may be
    missed crossings."""
    tracks = _tracks_by_id(frames)
    boxes = {(tid, f): o for tid, obs in tracks.items() for f, _, o in obs}
    events = [e for e in line_events(tracks, lines, anchor, ["target"], rule)
              if not (ignored and _inside(anchor_point(boxes[(e["track"], e["frame"])], anchor), ignored))]
    frange = (frames[0]["f"], frames[-1]["f"] + 1) if frames else (0, 0)
    out = {}
    for ln in lines:
        ev = [e for e in events if e["line"] == ln.id]
        crossed = {e["track"] for e in ev}
        low_conf = sum(1 for e in ev if e["track_confidence"] < LOW_CONF)
        near = near_line_track_ends(tracks, ln, anchor, crossed, frange)
        out[ln.id] = {"count": len(ev), "low": len(ev) - low_conf, "high": len(ev) + near}
    return out


# ---------- statistics ----------

def _summary(rows: list[dict]) -> dict:
    t = sum(r["true"] for r in rows)
    p = sum(r["pred"] for r in rows)
    with_truth = [r for r in rows if r["true"] > 0]
    zero = [r for r in rows if r["true"] == 0]
    # single-line errors on lines with enough truth for a ratio to mean something
    enough = [(r["pred"] - r["true"]) / r["true"] for r in rows if r["true"] >= MIN_TRUE_FOR_LINE_ERROR]
    return {"lines": len(rows), "true_total": t, "predicted_total": p,
            "lines_with_no_truth": len(zero), "predicted_on_lines_with_no_truth": sum(r["pred"] for r in zero),
            "line_error_p05": round(float(np.percentile(enough, 5)), 4) if len(enough) >= 10 else None,
            "line_error_p95": round(float(np.percentile(enough, 95)), 4) if len(enough) >= 10 else None,
            "lines_for_line_error": len(enough),
            "relative_error": round((p - t) / t, 4) if t else None,
            "mean_abs_error_per_line": round(float(np.mean([abs(r["pred"] - r["true"]) for r in rows])), 3) if rows else None,
            "mean_abs_relative_error_per_line": round(float(np.mean([abs(r["pred"] - r["true"]) / r["true"]
                                                                     for r in with_truth])), 4) if with_truth else None,
            "within_10_percent": round(float(np.mean([abs(r["pred"] - r["true"]) <= 0.1 * r["true"]
                                                     for r in with_truth])), 4) if with_truth else None,
            "app_range_covers_truth": round(float(np.mean([r["low"] <= r["true"] <= r["high"] for r in rows])), 4)
            if rows else None}


def bootstrap(rows: list[dict], seed: int = 0, reps: int = BOOTSTRAP_REPS) -> dict:
    """95% intervals for the summary numbers, resampling whole sequences with replacement."""
    by_seq: dict[str, list] = defaultdict(list)
    for r in rows:
        by_seq[r["sequence"]].append(r)
    names = sorted(by_seq)
    keys = ("relative_error", "mean_abs_relative_error_per_line", "within_10_percent", "app_range_covers_truth")
    if len(names) < MIN_SEQUENCES_FOR_INTERVAL:
        return {k: None for k in keys} | {"sequences": len(names),
                                           "method": f"no interval: fewer than {MIN_SEQUENCES_FOR_INTERVAL} clips"}
    rng = np.random.default_rng(seed)
    samples: dict[str, list[float]] = {k: [] for k in keys}
    dropped = 0
    for _ in range(reps):
        pick = rng.integers(0, len(names), len(names))
        s = _summary([r for i in pick for r in by_seq[names[i]]])
        dropped += s["relative_error"] is None
        for k in keys:
            if s[k] is not None:
                samples[k].append(s[k])
    return {k: ([round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)] if v else None)
            for k, v in samples.items()} | {"method": f"percentile bootstrap over sequences, {reps} resamples, seed {seed}",
                                            "sequences": len(names), "rough": len(names) < ROUGH_BELOW_SEQUENCES,
                                            "resamples_without_truth": int(dropped)}


# ---------- run ----------

def run(dataset: str, model_id: str = "rfdetr-nano", tracker: str = "bytetrack", threshold: float = 0.3,
        device: str = "auto", progress=None) -> dict:
    from .detectors import create
    from .runs import hardware, library_versions

    progress = progress or (lambda p, m: None)
    seqs = sequences(dataset)
    if not seqs:
        raise FileNotFoundError(f"{dataset} is not downloaded (see docs/COUNT-ACCURACY.md)")
    detector = create(model_id, device)
    info = detector.info()
    targets = TARGET_CLASSES[dataset]
    rows: dict[str, list] = {r: [] for r in COUNT_RULES}
    per_seq = []
    for k, seq in enumerate(seqs):
        progress(k / len(seqs), f"{seq['name']}")
        dets, det_fps = detect_sequence(dataset, seq, detector)
        pred = track_sequence(seq, dets, detector.class_names, targets, tracker, threshold)
        gt, ignored = truth(dataset, seq)
        lines = lines_for(seq["width"], seq["height"])
        seq_summary = {}
        for rule in COUNT_RULES:
            pc, tc = count_lines(pred, lines, ignored, rule=rule), count_lines(gt, lines, ignored, rule=rule)
            seq_rows = [{"sequence": seq["name"], "line": ln.id, "true": tc[ln.id]["count"],
                         "pred": pc[ln.id]["count"], "low": pc[ln.id]["low"], "high": pc[ln.id]["high"],
                         "condition": seq["condition"], "static_camera": seq["static_camera"]} for ln in lines]
            rows[rule] += seq_rows
            seq_summary[rule] = _summary(seq_rows)
        per_seq.append({"sequence": seq["name"], "condition": seq["condition"], "static_camera": seq["static_camera"],
                        "frames": len(seq["frames"]), "detect_fps": None if det_fps is None else round(det_fps, 1),
                        "by_rule": seq_summary})
    results = {}
    for rule, rs_all in rows.items():
        groups = {"all": rs_all, "static cameras": [r for r in rs_all if r["static_camera"]],
                  "moving or unstable cameras": [r for r in rs_all if not r["static_camera"]]}
        if dataset == "ua-detrac":
            for w in ("sunny", "cloudy", "rainy", "night"):
                groups[w] = [r for r in rs_all if r["condition"].startswith(w)]
        results[rule] = {"summary": {g: {**_summary(rs), "interval_95": bootstrap(rs)} for g, rs in groups.items()
                                     if rs}, "rows": rs_all}
    result = {"format": FORMAT, "version": VERSION, "dataset": dataset, "license": LICENSES[dataset],
              "created_at": now_iso(), "model": {k: info.get(k) for k in ("model_id", "name", "version",
                                                                         "weights_sha256", "device")},
              "tracker": tracker, "threshold": threshold, "target_classes": list(targets),
              "lines": {"horizontal_at_height": list(H_LINES), "vertical_at_width": list(V_LINES),
                        "anchor": "bottom_center"},
              "count_rules": {"once_per_track": "one crossing per track and line, in the direction of its net movement",
                              "every_crossing": "every change of side, including jitter back and forth"},
              "results": results, "sequences": per_seq,
              "hardware": hardware(), "libraries": library_versions(),
              "caveat": "Public footage, not yours. These numbers say how the counting holds up on scenes like "
                        "these; label a minute of your own footage to know how it does on yours."}
    out = paths.sub("benchmarks", "counts") / f"{dataset}-{model_id}-{tracker}-{now_iso().replace(':', '')}.json"
    write_json(out, result)
    progress(1.0, "Done")
    return result


def latest(dataset: str | None = None) -> list[dict]:
    base = paths.data_dir() / "benchmarks" / "counts"
    found = sorted(base.glob("*.json")) if base.exists() else []
    out = {}
    for p in found:
        d = read_json(p)
        if dataset and d["dataset"] != dataset:
            continue
        out[(d["dataset"], d["model"]["model_id"], d["tracker"], d["threshold"])] = d
    return [{**d, "results": {r: {"summary": v["summary"]} for r, v in d["results"].items()}} for d in out.values()]


def reference_for(model_id: str, tracker: str, class_totals: dict[str, int], rule: str = "once_per_track",
                  threshold: float | None = None, anchor: str | None = None,
                  results: list[dict] | None = None) -> list[dict]:
    """How this model and tracker did on public footage with known counts, for the classes on a line.

    Public footage is not your footage, so this never validates a count; it is shown beside an unvalidated
    count as a reference. `low`/`high` come from single lines, not from the pooled total: 90% of benchmark
    lines (with at least MIN_TRUE_FOR_LINE_ERROR true crossings) had a relative error between line_error_p05
    and line_error_p95, and true = count / (1 + error). `settings_match` is False when the run's detection
    threshold or anchor point differs from the benchmark's, and then no range is given."""
    results = latest() if results is None else results
    out = []
    for ds, targets in TARGET_CLASSES.items():
        if not any(k in targets for k in class_totals):
            continue
        count = sum(v for k, v in class_totals.items() if k in targets)
        found = [r for r in results if r["dataset"] == ds and r["model"]["model_id"] == model_id
                 and r["tracker"] == tracker and rule in r.get("results", {})]
        if not found:
            continue
        # prefer a result at the run's own threshold
        r = next((x for x in found if threshold is not None and abs(x["threshold"] - threshold) < 1e-9), found[-1])
        s = r["results"][rule]["summary"]["all"]
        bench_anchor = r.get("lines", {}).get("anchor", "bottom_center")
        mismatch = []
        if threshold is not None and abs(r["threshold"] - threshold) > 1e-9:
            mismatch.append(f"detection threshold {r['threshold']} (this run: {threshold})")
        if anchor is not None and anchor != bench_anchor:
            mismatch.append(f"anchor {bench_anchor.replace('_', ' ')} (this analysis: {anchor.replace('_', ' ')})")
        lo_e, hi_e = s.get("line_error_p05"), s.get("line_error_p95")
        ranged = not mismatch and lo_e is not None and hi_e is not None
        out.append({"dataset": ds, "dataset_name": r["license"]["dataset"], "license": r["license"]["license"],
                    "classes": [k for k in class_totals if k in targets], "count": count,
                    "threshold": r["threshold"], "anchor": bench_anchor, "created_at": r["created_at"],
                    "count_rule": rule, "sequences": s["interval_95"]["sequences"], "lines": s["lines"],
                    "relative_error": s["relative_error"], "interval_95": s["interval_95"]["relative_error"],
                    "interval_rough": s["interval_95"].get("rough", True),
                    "mean_abs_relative_error_per_line": s["mean_abs_relative_error_per_line"],
                    "line_error_90": [lo_e, hi_e] if lo_e is not None else None,
                    "quick_range_covered_truth": s["app_range_covers_truth"],
                    "settings_match": not mismatch, "mismatch": mismatch,
                    "low": (max(0, math.floor(count / (1 + hi_e))) if hi_e > -1 else 0) if ranged else None,
                    "high": (math.ceil(count / (1 + lo_e)) if lo_e > -1 else None) if ranged else None})
    return out


def table(result: dict) -> str:
    out = [f"{result['dataset']} · {result['model']['name']} · {result['tracker']}"]
    for rule, res in result["results"].items():
        out.append(f" count rule: {rule}")
        for g, s in res["summary"].items():
            iv = s["interval_95"]["relative_error"]
            ivs = (f"[{iv[0]:+.1%}, {iv[1]:+.1%}]{' rough' if s['interval_95']['rough'] else ''}" if iv
                   else "[too few clips]")
            out.append(f"  {g:28s} lines {s['lines']:3d}  true {s['true_total']:5d}  pred {s['predicted_total']:5d}  "
                       f"rel.err {s['relative_error']:+.1%} {ivs}  "
                       f"|err|/line {s['mean_abs_relative_error_per_line']:.1%} "
                       f"(90% of lines {s['line_error_p05'] or 0:+.0%} to {s['line_error_p95'] or 0:+.0%})  "
                       f"{s['predicted_on_lines_with_no_truth']} counted on {s['lines_with_no_truth']} empty lines  "
                       f"quick range covers truth {s['app_range_covers_truth']:.0%}")
    return "\n".join(out)


if __name__ == "__main__":  # pragma: no cover
    import sys

    r = run(sys.argv[1], *(sys.argv[2:3] or []))
    print(table(r))
    print(json.dumps({k: v["summary"]["all"] for k, v in r["results"].items()}, indent=1))
