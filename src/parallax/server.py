"""Local web API and UI host. Binds to 127.0.0.1 only.

Protections for a local server that a browser can reach:
- Host header must be localhost/127.0.0.1 (blocks DNS-rebinding attacks);
- every request that changes something needs the X-Parallax header (a cross-site page cannot
  send it without a CORS preflight, which this server never approves) and a same-origin
  Origin header when one is sent;
- ids are checked before they touch the filesystem; uploads are size-limited and typed.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import cv2
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import (
    __version__,
    agent,
    benchmark,
    countcheck,
    evaluate,
    export,
    ingest,
    labels,
    measure,
    paths,
    runs,
    synth,
    tables,
    worldstate,
)
from .detectors import ModelUnavailable, availability, load_cards
from .geometry import Calibration, CalibrationError
from .privacy import REFUSAL_MESSAGES, PrivacyRefusal
from .tracking import clean_settings, list_trackers
from .util import safe_id

MAX_UPLOAD_BYTES = int(os.environ.get("PARALLAX_MAX_UPLOAD_MB", "2048")) * 1024 * 1024
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}

app = FastAPI(title="parallax-lab", version=__version__, docs_url=None, redoc_url=None,  # Swagger UI loads from a CDN, which the CSP and offline use rule out; see #/api
              openapi_url="/api/openapi.json")

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_gpu = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parallax-job")


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    if host not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "This server only answers on localhost."}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin:
            o_host = origin.split("://", 1)[-1].split("/", 1)[0].rsplit(":", 1)[0].strip("[]")
            if o_host not in ALLOWED_HOSTS:
                return JSONResponse({"detail": "Cross-site requests are refused."}, status_code=403)
        if request.headers.get("x-parallax") != "1":
            return JSONResponse({"detail": "Missing X-Parallax header."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'")
    return response


def _err(status: int, msg: str):
    raise HTTPException(status_code=status, detail=msg)


def _id(v: str) -> str:
    try:
        return safe_id(v)
    except ValueError:
        _err(400, "That id is not valid.")


# ---------- jobs ----------

def _submit(kind: str, fn, *args, **kwargs) -> dict:
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": kind, "status": "queued", "progress": 0.0, "message": "Waiting for the previous job",
           "result": None, "error": None, "cancel": False}
    with _jobs_lock:
        _jobs[job_id] = job

    def progress(p, msg):
        job["progress"] = round(float(p), 4)
        job["message"] = msg

    def work():
        job["status"] = "running"
        try:
            job["result"] = fn(*args, progress=progress, **kwargs)
            job["status"] = "done"
            job["progress"] = 1.0
        except runs.RunCancelled:
            job["status"] = "cancelled"
            job["message"] = "Stopped."
        except (ModelUnavailable, PrivacyRefusal, ValueError, FileNotFoundError, PermissionError, KeyError) as e:
            job["status"] = "error"
            job["error"] = str(e).strip("'\"")
        except Exception as e:  # unexpected: keep the message, log the trace locally
            traceback.print_exc()
            job["status"] = "error"
            job["error"] = f"Something went wrong: {e}"

    _gpu.submit(work)
    return _public(job)


def _public(job: dict) -> dict:
    return {k: v for k, v in job.items() if k != "cancel"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        _err(404, "No such job.")
    return _public(job)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        _err(404, "No such job.")
    job["cancel"] = True
    return _public(job)


# ---------- system ----------

@app.get("/api/system")
def system():
    import importlib.metadata as md

    try:
        import torch

        mps = bool(torch.backends.mps.is_available())
    except ImportError:
        mps = False
    return {"version": __version__, "hardware": runs.hardware(), "mps_available": mps,
            "libraries": runs.library_versions(), "ffmpeg": bool(shutil.which("ffmpeg")),
            "data_dir": "data/" if Path(paths.data_dir()) == paths.REPO_ROOT / "data" else "custom (PARALLAX_DATA)",
            "refusals": REFUSAL_MESSAGES, "trackers_version": md.version("trackers")}


@app.get("/api/models")
def models():
    out = []
    for card in load_cards().values():
        out.append({k: v for k, v in card.items() if k not in ("params",)} | availability(card))
    return out


@app.get("/api/trackers")
def trackers_():
    return list_trackers()


# ---------- videos ----------

@app.get("/api/videos")
def videos():
    out = []
    for v in ingest.list_videos():
        v = dict(v)
        v["label_versions"] = len(labels.versions(v["id"]))
        v["runs"] = len(runs.list_runs(v["id"]))
        out.append(v)
    return out


@app.get("/api/videos/{video_id}")
def video(video_id: str):
    try:
        v = ingest.get_video(_id(video_id))
    except KeyError:
        _err(404, "No such clip.")
    return v | {"labels": labels.versions(v["id"]), "runs": runs.list_runs(v["id"])}


class SceneReq(BaseModel):
    scene: str


@app.get("/api/scenes")
def scenes():
    return [{"id": k, "title": f().title, "description": f().description, "frames": f().frames, "fps": f().fps}
            for k, f in synth.SCENES.items()]


@app.post("/api/scenes")
def make_scene(req: SceneReq):
    if req.scene not in synth.SCENES:
        _err(400, "Unknown scene.")
    return synth.ingest_scene(req.scene)


@app.post("/api/videos")
async def upload(file: UploadFile = File(...), origin: str = Form(...), owner: str = Form(...),
                 terms: str = Form(...), terms_checked: str = Form(...), analysis_allowed: str = Form(...),
                 derived_storage_allowed: str = Form("unknown"), license: str = Form(""), name: str = Form(""),
                 test_set: bool = Form(False), retention_days: int = Form(30),
                 file_last_modified_ms: float | None = Form(None)):
    try:
        st = ingest.SourceTerms(origin=origin, owner=owner, terms=terms, terms_checked=date.fromisoformat(terms_checked),
                                analysis_allowed=analysis_allowed, derived_storage_allowed=derived_storage_allowed,
                                license=license or None)
    except ValueError as e:
        _err(422, str(e))
    if st.analysis_allowed == "no":
        _err(422, "The terms forbid analysis, so the clip was not uploaded. Use footage you filmed or footage whose "
                  "license allows analysis.")
    suffix = Path(file.filename or "clip.mp4").suffix.lower()
    if suffix not in ingest.VIDEO_EXTENSIONS:
        _err(415, f"{suffix or 'That file'} is not a video type the lab reads ({', '.join(sorted(ingest.VIDEO_EXTENSIONS))}).")
    if not 1 <= retention_days <= 3650:
        _err(422, "Keep clips between 1 and 3650 days.")
    tmpdir = tempfile.mkdtemp(prefix="parallax-up-")
    try:
        tmp = Path(tmpdir) / f"upload{suffix}"
        size = 0
        with open(tmp, "wb") as f:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    _err(413, f"Clips can be at most {MAX_UPLOAD_BYTES // 2**20} MB.")
                f.write(chunk)
        try:
            meta = ingest.ingest(tmp, st, name=(name or Path(file.filename or "clip").stem)[:120], test_set=test_set,
                                 retention_days=retention_days, file_last_modified_ms=file_last_modified_ms)
        except ingest.NotAVideo as e:
            _err(415, str(e))
        except ingest.TermsForbidAnalysis as e:
            _err(422, str(e))
        return meta
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class VideoPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    test_set: bool | None = None


@app.patch("/api/videos/{video_id}")
def patch_video(video_id: str, req: VideoPatch):
    vid = _id(video_id)
    try:
        return ingest.update_video(vid, **{k: v for k, v in req.model_dump().items() if v is not None})
    except KeyError:
        _err(404, "No such clip.")
    except ValueError as e:
        _err(422, str(e))


class RecordingStartReq(BaseModel):
    local: str = Field(max_length=32, description="Wall-clock reading, e.g. 2026-05-01T14:03:22")
    time_zone: str = Field(max_length=64, description="IANA name (Europe/Madrid), UTC, or a fixed offset UTC-04:00")
    fold: int | None = Field(default=None, ge=0, le=1, description="Only for times that happen twice: 0 first, 1 second")
    confirm: bool = Field(default=False, description="false checks and previews; true stores")


@app.get("/api/videos/{video_id}/recording-start")
def recording_start(video_id: str):
    try:
        v = ingest.get_video(_id(video_id))
    except KeyError:
        _err(404, "No such clip.")
    return {"recorded_at": v.get("recorded_at"), "info": v.get("recorded_at_info"),
            "suggestion": v.get("recorded_at_suggestion"), "duration_s": v.get("duration_s")}


@app.post("/api/videos/{video_id}/recording-start")
def set_recording_start(video_id: str, req: RecordingStartReq):
    from .clocktime import ClockError, check

    vid = _id(video_id)
    try:
        if not req.confirm:
            return {"preview": check(ingest.get_video(vid), req.local, req.time_zone, req.fold)}
        meta = ingest.set_recording_start(vid, req.local, req.time_zone, req.fold)
        return {"recorded_at": meta["recorded_at"], "info": meta["recorded_at_info"],
                "suggestion": meta.get("recorded_at_suggestion")}
    except KeyError:
        _err(404, "No such clip.")
    except ClockError as e:
        raise HTTPException(status_code=422, detail={"message": str(e), "code": e.code, **e.extra}) from e


@app.delete("/api/videos/{video_id}/recording-start")
def clear_recording_start(video_id: str):
    try:
        meta = ingest.clear_recording_start(_id(video_id))
    except KeyError:
        _err(404, "No such clip.")
    return {"recorded_at": None, "info": None, "suggestion": meta.get("recorded_at_suggestion")}


@app.delete("/api/videos/{video_id}")
def delete_video(video_id: str):
    vid = _id(video_id)
    for r in runs.list_runs(vid):
        runs.delete_run(r["run_id"])
    ingest.delete_video(vid)
    shutil.rmtree(paths.labels_dir() / vid, ignore_errors=True)
    return {"deleted": vid}


@app.get("/api/videos/{video_id}/proxy.mp4")
def proxy(video_id: str):
    vid = _id(video_id)
    p = paths.videos_dir() / vid / "proxy.mp4"
    if not p.exists():
        _err(404, "This clip has no browser copy (ffmpeg was missing when it was added).")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/videos/{video_id}/frame/{n}.jpg")
def frame(video_id: str, n: int, w: int = 0):
    try:
        meta = ingest.get_video(_id(video_id))
    except KeyError:
        _err(404, "No such clip.")
    if not 0 <= n < meta["frame_count"]:
        _err(404, "No such frame.")
    cap = cv2.VideoCapture(str(ingest.video_path(meta)))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, img = cap.read()
    finally:
        cap.release()
    if not ok:
        _err(404, "Could not read that frame.")
    if 0 < w < img.shape[1]:
        img = cv2.resize(img, (w, int(img.shape[0] * w / img.shape[1])), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return Response(buf.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


# ---------- labels ----------

@app.get("/api/videos/{video_id}/labels")
def get_labels(video_id: str, version: int | None = None):
    vid = _id(video_id)
    if version is None:
        lab = labels.latest(vid)
        return lab or {"versions": []}
    try:
        return labels.get(vid, version)
    except KeyError:
        _err(404, "No such label version.")


@app.post("/api/videos/{video_id}/labels")
def save_labels(video_id: str, req: labels.LabelSet):
    try:
        meta = ingest.get_video(_id(video_id))
        return labels.save(meta, req)
    except KeyError:
        _err(404, "No such clip.")
    except ValueError as e:
        _err(422, str(e))


# ---------- runs ----------

@app.post("/api/runs")
def start_run(spec: runs.RunSpec):
    try:
        ingest.get_video(_id(spec.video_id))
    except KeyError:
        _err(404, "No such clip.")
    cards = load_cards()
    if spec.model_id not in cards:
        _err(400, f"No model named {spec.model_id}.")
    av = availability(cards[spec.model_id])
    if not av["available"]:
        _err(409, f"{cards[spec.model_id]['name']} cannot run: {av['reason']} The lab will not switch to another model.")
    try:  # refuse bad or identifying tracker settings now, not halfway through a background job
        clean_settings(spec.tracker, spec.tracker_settings)
    except PrivacyRefusal as e:
        _err(403, str(e))
    except ValueError as e:
        _err(422, str(e))
    job_ref: dict = {}

    def task(progress):
        return runs.execute(spec, progress=progress, cancelled=lambda: _jobs[job_ref["id"]]["cancel"])

    job = _submit("run", task)
    job_ref["id"] = job["id"]
    return job


@app.get("/api/runs")
def list_runs(video_id: str | None = None):
    return runs.list_runs(_id(video_id) if video_id else None)


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    try:
        rec = runs.get_record(_id(run_id))
    except KeyError:
        _err(404, "No such run.")
    folder = paths.runs_dir() / rec["run_id"]
    rep = folder / "reproduction.json"
    from .util import read_json

    return rec | {"analyses": measure.list_analyses(rec["run_id"]),
                  "evaluation": evaluate.get_evaluation(rec["run_id"]),
                  "reproduction": read_json(rep) if rep.exists() else None,
                  "annotated": (folder / "annotated.mp4").exists()}


@app.get("/api/runs/{run_id}/tracks")
def get_run_tracks(run_id: str):
    try:
        return runs.get_tracks(_id(run_id))
    except FileNotFoundError:
        _err(404, "No such run.")


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str):
    runs.delete_run(_id(run_id))
    return {"deleted": run_id}


@app.post("/api/runs/{run_id}/reproduce")
def reproduce(run_id: str):
    rid = _id(run_id)
    try:
        runs.get_record(rid)
    except KeyError:
        _err(404, "No such run.")
    return _submit("reproduce", lambda progress: runs.reproduce(rid, progress=progress))


class EvalReq(BaseModel):
    label_version: int | None = None


@app.post("/api/runs/{run_id}/evaluate")
def run_evaluate(run_id: str, req: EvalReq):
    try:
        return evaluate.evaluate_run(_id(run_id), req.label_version)
    except KeyError:
        _err(404, "No such run or label version.")
    except ValueError as e:
        _err(422, str(e))


@app.post("/api/runs/{run_id}/analyses")
def run_analysis(run_id: str, geo: measure.Geometry):
    try:
        return measure.analyze(_id(run_id), geo)
    except KeyError:
        _err(404, "No such run.")
    except (ValueError, CalibrationError) as e:
        _err(422, str(e))


@app.get("/api/runs/{run_id}/analyses/{analysis_id}")
def get_analysis(run_id: str, analysis_id: str):
    try:
        return measure.get_analysis(_id(run_id), _id(analysis_id))
    except KeyError:
        _err(404, "No such analysis.")


@app.get("/api/runs/{run_id}/analyses/{analysis_id}/table.csv")
def analysis_table(run_id: str, analysis_id: str):
    try:
        an = measure.get_analysis(_id(run_id), _id(analysis_id))
        rec = runs.get_record(_id(run_id))
    except KeyError:
        _err(404, "No such analysis.")
    try:
        video = ingest.get_video(rec["video"]["id"])
    except KeyError:
        video = rec["video"]  # clip deleted since: fall back to the terms recorded with the run
    recorded_at = video.get("recorded_at")
    derived = video["terms"].get("derived_storage_allowed", "unknown")
    if derived == "no":
        _err(403, "This clip's terms do not allow storing derived data, so the lab will not write a table of it.")
    local_only = derived != "yes"
    name = an["analysis_id"] + ("-local-only" if local_only else "")
    return Response(tables.analysis_csv(an, recorded_at, local_only), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


class CalibReq(BaseModel):
    image_px: list[list[float]]
    ground_m: list[list[float]]
    check: dict | None = None


@app.post("/api/calibration/check")
def calibration_check(req: CalibReq):
    try:
        cal = Calibration(image_px=[tuple(p) for p in req.image_px], ground_m=[tuple(p) for p in req.ground_m],
                          check=req.check)
    except CalibrationError as e:
        _err(422, str(e))
    return {"reprojection_error_m": round(cal.reprojection_error_m, 4), "check": cal.check_result(),
            "grid": cal.grid_lines_px(1.0)}


class AnnotateReq(BaseModel):
    analysis_id: str | None = None
    blur_people: bool = True


@app.post("/api/runs/{run_id}/annotated")
def make_annotated(run_id: str, req: AnnotateReq):
    from . import annotate

    rid = _id(run_id)
    geo = measure.get_analysis(rid, _id(req.analysis_id))["geometry"] if req.analysis_id else None
    return _submit("annotate", lambda progress: str(annotate.render(rid, geo, req.blur_people, progress=progress).name))


@app.get("/api/runs/{run_id}/annotated.mp4")
def get_annotated(run_id: str):
    p = paths.runs_dir() / _id(run_id) / "annotated.mp4"
    if not p.exists():
        _err(404, "Make the annotated video first.")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/runs/{run_id}/record.json")
def download_record(run_id: str):
    p = paths.runs_dir() / _id(run_id) / "record.json"
    if not p.exists():
        _err(404, "No such run.")
    return FileResponse(p, media_type="application/json", filename=f"{run_id}-record.json")


@app.get("/api/runs/{run_id}/worldstate.ndjson")
def stream_worldstate(run_id: str, analysis_id: str | None = None):
    rid = _id(run_id)
    try:
        rec = runs.get_record(rid)
    except KeyError:
        _err(404, "No such run.")
    cal, anchor = None, "bottom_center"
    if analysis_id:
        an = measure.get_analysis(rid, _id(analysis_id))
        anchor = an["geometry"]["anchor"]
        if an["calibration_check"].get("passed"):
            cal = Calibration.from_dict(an["geometry"]["calibration"])
    msgs = worldstate.build(runs.get_tracks(rid), rec, cal, anchor)
    return StreamingResponse(worldstate.to_ndjson(msgs), media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="{rid}-worldstate.ndjson"'})


# ---------- compare ----------

@app.get("/api/compare")
def compare(a: str, b: str):
    try:
        ra, rb = runs.get_record(_id(a)), runs.get_record(_id(b))
    except KeyError:
        _err(404, "No such run.")
    ea, eb = evaluate.get_evaluation(ra["run_id"]), evaluate.get_evaluation(rb["run_id"])
    diffs = []
    if ra["video"]["sha256"] != rb["video"]["sha256"]:
        diffs.append({"what": "clip", "a": ra["video"]["name"], "b": rb["video"]["name"]})
    if ra["video"]["frame_range"] != rb["video"]["frame_range"]:
        diffs.append({"what": "frames", "a": ra["video"]["frame_range"], "b": rb["video"]["frame_range"]})
    for k in ("model_id", "threshold", "device", "weights_sha256"):
        if ra["model"].get(k) != rb["model"].get(k):
            diffs.append({"what": f"model.{k}", "a": ra["model"].get(k), "b": rb["model"].get(k)})
    if ra["tracker"]["id"] != rb["tracker"]["id"]:
        diffs.append({"what": "tracker", "a": ra["tracker"]["name"], "b": rb["tracker"]["name"]})
    else:
        for k in sorted(set(ra["tracker"]["settings"]) | set(rb["tracker"]["settings"])):
            va, vb = ra["tracker"]["settings"].get(k), rb["tracker"]["settings"].get(k)
            if va != vb:
                diffs.append({"what": f"tracker.{k}", "a": va, "b": vb})
    for k in sorted(set(ra["libraries"]) | set(rb["libraries"])):
        if ra["libraries"].get(k) != rb["libraries"].get(k):
            diffs.append({"what": f"library.{k}", "a": ra["libraries"].get(k), "b": rb["libraries"].get(k)})
    same_labels = bool(ea and eb and ea["labels_sha256"] == eb["labels_sha256"] and ea["segment"] == eb["segment"])
    metrics = {}
    if ea and eb and ea["tracking"].get("status") == "ok" and eb["tracking"].get("status") == "ok":
        for m in ("HOTA", "MOTA", "IDF1", "AssA", "DetA", "IDSW", "FP", "FN"):
            metrics[m] = {"a": ea["tracking"][m], "b": eb["tracking"][m],
                          "delta": round(eb["tracking"][m] - ea["tracking"][m], 4)}
    attribution = None
    if metrics and same_labels:
        changed = [d["what"] for d in diffs if not d["what"].startswith("library.")]
        if len(changed) == 1:
            attribution = f"Only one setting differs ({changed[0]}), so the score change comes from it."
        elif not changed:
            attribution = "Nothing in the run settings differs; any change comes from library versions or randomness."
        else:
            attribution = (f"{len(changed)} settings differ ({', '.join(changed)}). Change one at a time to know which "
                           "one moved the score.")
    return {"a": _brief(ra), "b": _brief(rb), "differences": diffs, "metrics": metrics,
            "same_labels": same_labels, "attribution": attribution,
            "evaluations": {"a": ea is not None, "b": eb is not None},
            "failures": {"a": ea["failure_counts"] if ea else None, "b": eb["failure_counts"] if eb else None}}


def _brief(r: dict) -> dict:
    return {"run_id": r["run_id"], "model": r["model"]["name"], "tracker": r["tracker"]["name"],
            "threshold": r["model"]["threshold"], "created_at": r["created_at"], "timing": r["timing"]}


# ---------- export ----------

class ExportReq(BaseModel):
    analysis_id: str


@app.post("/api/runs/{run_id}/export/preview")
def export_preview(run_id: str, req: ExportReq):
    try:
        return export.preview(_id(run_id), _id(req.analysis_id))
    except KeyError:
        _err(404, "No such run or analysis.")


@app.post("/api/runs/{run_id}/export")
def export_create(run_id: str, req: ExportReq):
    try:
        return export.create(_id(run_id), _id(req.analysis_id))
    except KeyError:
        _err(404, "No such run or analysis.")
    except export.ExportRefused as e:
        return JSONResponse({"detail": "Export refused.", "gates": e.gates}, status_code=422)


@app.get("/api/exports")
def exports():
    return export.list_exports()


@app.get("/api/exports/{export_id}.json")
def get_export(export_id: str, redact_hardware: bool = False):
    try:
        doc = export.get_export(_id(export_id))
    except KeyError:
        _err(404, "No such export.")
    if redact_hardware:
        doc = export.redact_hardware(doc)
    return JSONResponse(doc, headers={"Content-Disposition": f'attachment; filename="{export_id}.json"'})


# ---------- agent ----------

class AgentReq(BaseModel):
    spec: agent.AgentSpec
    analysis_id: str | None = None
    inject: dict | None = None


@app.post("/api/runs/{run_id}/agent")
def run_agent(run_id: str, req: AgentReq):
    try:
        return agent.run_agent(_id(run_id), req.spec, _id(req.analysis_id) if req.analysis_id else None, req.inject)
    except PrivacyRefusal as e:
        _err(403, str(e))
    except KeyError:
        _err(404, "No such run or analysis.")
    except ValueError as e:
        _err(422, str(e))


# ---------- benchmark ----------

@app.get("/api/benchmark/mot17")
def bench_status():
    return benchmark.status()


class BenchDownload(BaseModel):
    accept_license: bool = False


@app.post("/api/benchmark/mot17/download")
def bench_download(req: BenchDownload):
    if not req.accept_license:
        _err(403, "Confirm that you accept MOT17's license (CC BY-NC-SA 3.0, non-commercial) to download it.")
    return _submit("download", lambda progress: benchmark.download(True))


class BenchRun(BaseModel):
    trackers: list[str] | None = None
    detector: str = "FRCNN"


@app.post("/api/benchmark/mot17/run")
def bench_run(req: BenchRun):
    return _submit("benchmark", lambda progress: benchmark.run(req.trackers, req.detector, progress=progress))


@app.get("/api/countcheck")
def countcheck_status():
    """Latest line-count accuracy results on public footage (run with `parallax countcheck`)."""
    return {"licenses": countcheck.LICENSES,
            "downloaded": {ds: [x["name"] for x in countcheck.sequences(ds)] for ds in countcheck.TARGET_CLASSES},
            "results": countcheck.latest()}


# ---------- UI ----------

_WEB = paths.REPO_ROOT / "web" / "dist"


@app.get("/{path:path}", include_in_schema=False)
def ui(path: str):
    if path.startswith("api/"):
        _err(404, "No such endpoint.")
    if not _WEB.exists():
        return Response("The interface is not built yet. Run: cd web && npm install && npm run build", media_type="text/plain")
    target = (_WEB / path).resolve()
    if path and target.is_file() and _WEB.resolve() in target.parents:
        return FileResponse(target)
    return FileResponse(_WEB / "index.html")


def main(port: int = 4490) -> None:
    import uvicorn

    due = ingest.sweep_retention(apply=True)
    if due:
        print(f"Retention: deleted {len(due)} clip(s) past their delete-after date: {', '.join(due)}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
