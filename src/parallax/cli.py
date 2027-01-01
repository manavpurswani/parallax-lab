"""Command line: `parallax <command>`. Run `parallax -h` for the list."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="parallax", description="parallax-lab: measured facts from video.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="start the local app on 127.0.0.1")
    s.add_argument("--port", type=int, default=4490)

    s = sub.add_parser("scene", help="generate a synthetic scene with known truth and add it")
    s.add_argument("name", choices=["crossing", "perspective", "occlusion", "dwell"])

    s = sub.add_parser("ingest", help="add a local clip with its source terms")
    s.add_argument("path")
    s.add_argument("--origin", required=True)
    s.add_argument("--owner", required=True)
    s.add_argument("--terms", required=True)
    s.add_argument("--terms-checked", default=date.today().isoformat())
    s.add_argument("--analysis-allowed", choices=["yes", "no", "unknown"], required=True)
    s.add_argument("--derived-storage-allowed", choices=["yes", "no", "unknown"], default="unknown")
    s.add_argument("--test-set", action="store_true")
    s.add_argument("--retention-days", type=int, default=30)

    sub.add_parser("videos", help="list stored clips")
    sub.add_parser("models", help="list model cards and whether they can run here")

    s = sub.add_parser("run", help="detect and track a clip")
    s.add_argument("video_id")
    s.add_argument("--model", default="blob-synthetic")
    s.add_argument("--tracker", default="bytetrack")
    s.add_argument("--threshold", type=float, default=0.3)
    s.add_argument("--device", default="auto")
    s.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="tracker setting")

    s = sub.add_parser("evaluate", help="score a run against the clip's labels")
    s.add_argument("run_id")
    s.add_argument("--labels", type=int)

    s = sub.add_parser("reproduce", help="re-run from a run record and compare outputs")
    s.add_argument("run_id")

    s = sub.add_parser("worldstate", help="print a run's world-state stream (NDJSON)")
    s.add_argument("run_id")

    s = sub.add_parser("validate-export", help="check an evidence export file")
    s.add_argument("path")

    s = sub.add_parser("copy-export", help="write a stored export to a file, optionally without hardware details")
    s.add_argument("export_id")
    s.add_argument("out")
    s.add_argument("--redact-hardware", action="store_true",
                   help="replace chip, memory and OS build with 'redacted' (use for files you share)")

    s = sub.add_parser("bench", help="benchmark trackers on MOT17 (non-commercial license)")
    s.add_argument("--accept-license", action="store_true")
    s.add_argument("--detector", default="FRCNN", choices=["FRCNN", "SDP", "DPM"])

    s = sub.add_parser("countcheck", help="line-count error against public ground truth (non-commercial datasets)")
    s.add_argument("dataset", choices=["mot17", "ua-detrac"])
    s.add_argument("--model", default="rfdetr-nano")
    s.add_argument("--tracker", default="bytetrack")
    s.add_argument("--threshold", type=float, default=0.3)
    s.add_argument("--device", default="auto")
    s.add_argument("--accept-license", action="store_true", help="download the dataset if it is missing")

    s = sub.add_parser("retention", help="list (or delete with --apply) clips past their delete-after date")
    s.add_argument("--apply", action="store_true")

    a = p.parse_args(argv)
    if a.cmd == "serve":
        from .server import main as serve

        print(f"parallax-lab on http://127.0.0.1:{a.port}")
        serve(a.port)
        return 0
    if a.cmd == "scene":
        from .synth import ingest_scene

        _print(ingest_scene(a.name))
    elif a.cmd == "ingest":
        from .ingest import SourceTerms, TermsForbidAnalysis, ingest

        terms = SourceTerms(origin=a.origin, owner=a.owner, terms=a.terms,
                            terms_checked=date.fromisoformat(a.terms_checked), analysis_allowed=a.analysis_allowed,
                            derived_storage_allowed=a.derived_storage_allowed)
        try:
            _print(ingest(a.path, terms, test_set=a.test_set, retention_days=a.retention_days))
        except TermsForbidAnalysis as e:
            print(e, file=sys.stderr)
            return 2
    elif a.cmd == "videos":
        from .ingest import list_videos

        for v in list_videos():
            print(f"{v['id']}  {v['name']}  {v['frame_count']} frames @ {v['fps']} fps  terms: {v['terms']['analysis_allowed']}")
    elif a.cmd == "models":
        from .detectors import availability, load_cards

        for c in load_cards().values():
            av = availability(c)
            print(f"{c['id']:<16} {c['license']:<22} {'ready' if av['available'] else 'unavailable'}  {av['reason'] or ''}")
    elif a.cmd == "run":
        from .detectors import ModelUnavailable
        from .runs import RunSpec, execute

        settings = dict(kv.split("=", 1) for kv in a.set)
        try:
            rec = execute(RunSpec(video_id=a.video_id, model_id=a.model, tracker=a.tracker, threshold=a.threshold,
                                  device=a.device, tracker_settings=settings),
                          progress=lambda p, m: print(f"\r{int(p * 100):3d}%  {m:<60}", end="", file=sys.stderr))
        except ModelUnavailable as e:
            print(f"\nStopped: {e}", file=sys.stderr)
            return 2
        print(file=sys.stderr)
        _print({k: rec[k] for k in ("run_id", "summary", "timing")})
    elif a.cmd == "evaluate":
        from .evaluate import evaluate_run

        e = evaluate_run(a.run_id, a.labels)
        _print({"tracking": e["tracking"], "failure_counts": e["failure_counts"]})
    elif a.cmd == "reproduce":
        from .runs import reproduce

        _print(reproduce(a.run_id))
    elif a.cmd == "worldstate":
        from .runs import get_record, get_tracks
        from .worldstate import build, to_ndjson

        for line in to_ndjson(build(get_tracks(a.run_id), get_record(a.run_id))):
            sys.stdout.write(line)
    elif a.cmd == "validate-export":
        from .export import validate_file

        problems = validate_file(a.path)
        if problems:
            print("\n".join(problems))
            return 1
        print("valid")
    elif a.cmd == "copy-export":
        from pathlib import Path

        from .export import get_export, redact_hardware

        try:
            doc = get_export(a.export_id)
        except KeyError:
            print(f"no export {a.export_id}", file=sys.stderr)
            return 2
        if a.redact_hardware:
            doc = redact_hardware(doc)
        Path(a.out).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        print(a.out)
    elif a.cmd == "bench":
        from . import benchmark

        if not benchmark.status()["downloaded"]:
            if not a.accept_license:
                print("MOT17 is CC BY-NC-SA 3.0 (non-commercial). Re-run with --accept-license to download it.")
                return 2
            benchmark.download(True)
        r = benchmark.run(detector=a.detector)
        _print(r["summary"])
    elif a.cmd == "countcheck":
        from . import countcheck
        from .detectors import ModelUnavailable

        lic = countcheck.LICENSES[a.dataset]
        print(f"{lic['dataset']}: {lic['license']} ({lic['url']}, checked {lic['checked']})", file=sys.stderr)
        if not countcheck.sequences(a.dataset):
            if not a.accept_license:
                print(f"Not downloaded. {lic['license']} is non-commercial; re-run with --accept-license to download "
                      "it (about 400 MB for MOT17, 1 GB for UA-DETRAC).", file=sys.stderr)
                return 2
            if a.dataset == "mot17":
                countcheck.download_mot17_frames(True)
            else:
                countcheck.download_detrac(True, progress=lambda p, m: print(f"{int(p * 100):3d}%  {m}", file=sys.stderr))
        try:
            r = countcheck.run(a.dataset, a.model, a.tracker, a.threshold, a.device,
                               progress=lambda p, m: print(f"\r{int(p * 100):3d}%  {m:<60}", end="", file=sys.stderr))
        except ModelUnavailable as e:
            print(f"\nStopped: {e}", file=sys.stderr)
            return 2
        print(file=sys.stderr)
        print(countcheck.table(r))
    elif a.cmd == "retention":
        from .ingest import sweep_retention

        due = sweep_retention(apply=a.apply)
        print(("Deleted: " if a.apply else "Due for deletion: ") + (", ".join(due) or "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
