import pytest
from fastapi.testclient import TestClient

from parallax.server import app

H = {"x-parallax": "1"}


@pytest.fixture(scope="module")
def client():
    return TestClient(app, base_url="http://127.0.0.1:4490")


def test_foreign_host_refused():
    c = TestClient(app, base_url="http://evil.example")
    assert c.get("/api/system").status_code == 403


def test_post_needs_custom_header_and_same_origin(client):
    assert client.post("/api/scenes", json={"scene": "crossing"}).status_code == 403
    r = client.post("/api/scenes", json={"scene": "crossing"}, headers={**H, "origin": "https://evil.example"})
    assert r.status_code == 403


def test_models_and_trackers(client):
    models = client.get("/api/models").json()
    ids = {m["id"] for m in models}
    assert {"blob-synthetic", "rfdetr-nano"} <= ids
    agpl = next(m for m in models if m["id"] == "yolo11n-agpl")
    assert agpl["license_flag"] == "AGPL-3.0"
    trackers = client.get("/api/trackers").json()
    assert {t["id"] for t in trackers} == {"bytetrack", "sort", "ocsort", "botsort"}
    assert all(not any("reid" in s["name"] for s in t["settings"]) for t in trackers)


def test_full_flow_over_http(client):
    v = client.post("/api/scenes", json={"scene": "crossing"}, headers=H).json()
    job = client.post("/api/runs", json={"video_id": v["id"], "model_id": "blob-synthetic", "tracker": "sort"},
                      headers=H).json()
    import time

    for _ in range(200):
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.1)
    assert j["status"] == "done", j
    run_id = j["result"]["run_id"]
    e = client.post(f"/api/runs/{run_id}/evaluate", json={}, headers=H).json()
    assert e["tracking"]["status"] == "ok"
    s = v["synthetic"]
    a = client.post(f"/api/runs/{run_id}/analyses", headers=H, json={
        "lines": [{"id": "L1", "a": s["line"][0], "b": s["line"][1]}], "anchor": "center", "bucket_s": 5}).json()
    pv = client.post(f"/api/runs/{run_id}/export/preview", json={"analysis_id": a["analysis_id"]}, headers=H).json()
    assert pv["would_export"]
    ws = client.get(f"/api/runs/{run_id}/worldstate.ndjson")
    assert ws.text.splitlines()[0].startswith('{"kind":"header"')
    frame = client.get(f"/api/videos/{v['id']}/frame/10.jpg")
    assert frame.headers["content-type"] == "image/jpeg"


def test_bad_ids_rejected(client):
    assert client.get("/api/videos/..%2F..%2Fetc").status_code in (400, 404)
    assert client.get("/api/runs/bad$id").status_code == 400


def test_upload_refuses_forbidden_terms(client):
    r = client.post("/api/videos", headers=H, files={"file": ("a.mp4", b"0000", "video/mp4")},
                    data={"origin": "x", "owner": "y", "terms": "no analysis", "terms_checked": "2026-12-01",
                          "analysis_allowed": "no"})
    assert r.status_code == 422


def test_upload_refuses_non_video(client):
    r = client.post("/api/videos", headers=H, files={"file": ("a.txt", b"hello", "text/plain")},
                    data={"origin": "x", "owner": "y", "terms": "mine", "terms_checked": "2026-12-01",
                          "analysis_allowed": "yes"})
    assert r.status_code == 415


def test_follow_person_refused_over_http(client, crossing_run):
    import json
    from pathlib import Path

    from parallax import paths

    p = Path(paths.runs_dir()) / crossing_run["run_id"] / "tracks.json"
    doc = json.loads(p.read_text())
    original = p.read_text()
    doc["class_names"] = ["person", "block"]
    p.write_text(json.dumps(doc))
    try:
        tid = next(o[6] for fr in doc["frames"] for o in fr["o"] if o[5] == 0)
        r = client.post(f"/api/runs/{crossing_run['run_id']}/agent", headers=H,
                        json={"spec": {"behaviour": "follow", "start": [0, 0], "target_id": tid}})
        assert r.status_code == 403
        assert "will not follow a person" in r.json()["detail"]
    finally:
        p.write_text(original)


def test_identifying_tracker_settings_refused_before_the_job_starts(client, crossing):
    base = {"video_id": crossing["id"], "model_id": "blob-synthetic", "tracker": "botsort"}
    r = client.post("/api/runs", headers=H, json=base | {"tracker_settings": {"reid_model": "osnet"}})
    assert r.status_code == 403 and "re-identification" in r.json()["detail"]
    r = client.post("/api/runs", headers=H, json=base | {"tracker_settings": {"no_such_setting": 1}})
    assert r.status_code == 422
