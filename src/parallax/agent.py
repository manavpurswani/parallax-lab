"""A simulated point robot that consumes the world-state stream.

It shows how perception errors become behaviour errors. The robot lives on the ground plane
(metres, if the run is calibrated) or on the image plane (pixels). It only ever sees the
world-state stream; its safety is scored against a reference world: the scene generator's
truth for synthetic clips, or the clean run when errors were injected.

Behaviours:
- avoid: drive from start to goal, replanning on an occupancy grid every frame, keeping a
  safety radius around every object and where it will be shortly;
- wait_cross: wait at the start until a crossing corridor is clear, then cross;
- follow: follow one track at a distance. Never a person (privacy.py, owner's decision).

This is a teaching simulation. It makes no claim about real robots or their safety.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterable

import numpy as np
from pydantic import BaseModel, Field

from .privacy import PrivacyRefusal, check_follow_target


class AgentSpec(BaseModel):
    behaviour: str = Field(pattern="^(avoid|wait_cross|follow)$")
    start: tuple[float, float]
    goal: tuple[float, float] | None = None
    corridor: list[tuple[float, float]] | None = None  # wait_cross: polygon that must be empty
    target_id: int | None = None  # follow
    speed: float = Field(default=2.0, gt=0)  # units per second
    radius: float = Field(default=1.0, gt=0)  # safety radius around each object
    follow_distance: float = Field(default=2.0, gt=0)
    lookahead_s: float = Field(default=1.0, ge=0, le=5)
    cell: float | None = None  # grid cell size; default radius / 2


def _space(header: dict) -> str:
    return "ground" if header["ground"]["calibrated"] else "image"


def _xy(obj: dict, space: str):
    return obj["ground_xy"] if space == "ground" else obj["image_xy"]


def _v(obj: dict, space: str):
    v = obj["ground_v"] if space == "ground" else obj["image_v"]
    return v or [0.0, 0.0]


def _inside(poly, p) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _astar(start, goal, blocked: set[tuple[int, int]], bounds) -> list[tuple[int, int]] | None:
    (x0, y0, x1, y1) = bounds
    if goal in blocked:
        blocked = blocked - {goal}
    open_ = [(0.0, start)]
    came: dict = {start: None}
    g = {start: 0.0}
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    while open_:
        _, cur = heapq.heappop(open_)
        if cur == goal:
            path = []
            while cur is not None:
                path.append(cur)
                cur = came[cur]
            return path[::-1]
        for dx, dy in steps:
            nb = (cur[0] + dx, cur[1] + dy)
            if not (x0 <= nb[0] <= x1 and y0 <= nb[1] <= y1) or nb in blocked:
                continue
            ng = g[cur] + math.hypot(dx, dy)
            if ng < g.get(nb, float("inf")):
                g[nb] = ng
                came[nb] = cur
                heapq.heappush(open_, (ng + math.hypot(goal[0] - nb[0], goal[1] - nb[1]), nb))
        if len(came) > 40000:
            break
    return None


def simulate(stream: Iterable[dict], spec: AgentSpec) -> dict:
    it = iter(stream)
    header = next(it)
    if header.get("kind") != "header":
        raise ValueError("the stream must start with its header")
    space = _space(header)
    unit = "m" if space == "ground" else "px"
    pos = np.array(spec.start, float)
    cell = spec.cell or spec.radius / 2
    state = "waiting" if spec.behaviour == "wait_cross" else "moving"
    traj = []
    reached_t = None
    lost_t = None
    target_class = None
    prev_t = None
    replans = 0
    for msg in it:
        if msg.get("kind") != "state":
            continue
        t = msg["t"]
        dt = 0.0 if prev_t is None else max(0.0, t - prev_t)
        prev_t = t
        objs = [o for o in msg["objects"] if _xy(o, space) is not None]
        if spec.behaviour == "follow":
            tgt = next((o for o in objs if o["id"] == spec.target_id), None)
            if tgt is not None:
                if target_class is None:
                    target_class = tgt["class"]
                    check_follow_target(target_class)  # raises PrivacyRefusal for people
                goal = np.array(_xy(tgt, space))
                d = np.linalg.norm(goal - pos)
                if d > spec.follow_distance:
                    pos = pos + (goal - pos) / d * min(spec.speed * dt, d - spec.follow_distance)
                state = "following"
            else:
                if target_class is not None and lost_t is None:
                    lost_t = t
                state = "target lost" if target_class is not None else "waiting for target"
        elif spec.behaviour == "wait_cross":
            goal = np.array(spec.goal if spec.goal is not None else spec.start, float)
            if state == "waiting":
                corridor = spec.corridor or []
                busy = False
                for o in objs:
                    p = np.array(_xy(o, space))
                    future = p + np.array(_v(o, space)) * spec.lookahead_s * 3
                    if corridor and (_inside(corridor, p) or _inside(corridor, future)):
                        busy = True
                        break
                if not busy:
                    state = "crossing"
            if state == "crossing":
                d = np.linalg.norm(goal - pos)
                if d <= spec.speed * dt or d < 1e-6:
                    pos = goal
                    state = "arrived"
                    reached_t = reached_t or t
                else:
                    pos = pos + (goal - pos) / d * spec.speed * dt
        else:  # avoid
            goal = np.array(spec.goal if spec.goal is not None else spec.start, float)
            if state in ("moving", "blocked"):
                blocked = set()
                inflate = int(math.ceil(spec.radius / cell))
                horizon = [spec.lookahead_s * i / 4 for i in range(5)] if spec.lookahead_s else [0.0]
                for o in objs:
                    for k in horizon:
                        p = np.array(_xy(o, space)) + np.array(_v(o, space)) * k
                        cx, cy = int(round(p[0] / cell)), int(round(p[1] / cell))
                        for dx in range(-inflate, inflate + 1):
                            for dy in range(-inflate, inflate + 1):
                                if dx * dx + dy * dy <= inflate * inflate:
                                    blocked.add((cx + dx, cy + dy))
                s = (int(round(pos[0] / cell)), int(round(pos[1] / cell)))
                gcell = (int(round(goal[0] / cell)), int(round(goal[1] / cell)))
                pad = 10
                bounds = (min(s[0], gcell[0]) - pad * inflate, min(s[1], gcell[1]) - pad * inflate,
                          max(s[0], gcell[0]) + pad * inflate, max(s[1], gcell[1]) + pad * inflate)
                path = _astar(s, gcell, blocked - {s}, bounds)
                replans += 1
                step = spec.speed * dt
                if path and len(path) > 1:
                    # walk along the path as far as this frame's step allows
                    remaining = step
                    for nxt in path[1:]:
                        target = np.array(nxt, float) * cell
                        d = np.linalg.norm(target - pos)
                        if d <= remaining:
                            pos = target
                            remaining -= d
                        else:
                            pos = pos + (target - pos) / max(d, 1e-9) * remaining
                            break
                    state = "moving"
                elif path is None:
                    state = "blocked"  # no free path this frame; stay put and try again next frame
                if np.linalg.norm(goal - pos) <= cell:
                    pos = goal
                    state = "arrived"
                    reached_t = reached_t or t
        traj.append([round(t, 4), round(float(pos[0]), 4), round(float(pos[1]), 4), state])
    path_len = float(sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(traj, traj[1:])))
    return {
        "format": "parallax.agent-run",
        "version": 1,
        "behaviour": spec.behaviour,
        "space": space,
        "unit": unit,
        "spec": spec.model_dump(),
        "trajectory": traj,
        "reached_goal_at_s": reached_t,
        "target_lost_at_s": lost_t,
        "target_class": target_class,
        "path_length": round(path_len, 3),
        "replans": replans,
    }


def score_against(result: dict, reference: Iterable[dict], spec: AgentSpec) -> dict:
    """Clearance and collisions measured against a reference world-state (truth or the clean run)."""
    it = iter(reference)
    header = next(it)
    space = _space(header)
    by_t = {round(row[0], 4): (row[1], row[2]) for row in result["trajectory"]}
    min_clear = float("inf")
    collisions = 0
    collision_times = []
    in_collision = False
    for msg in it:
        if msg.get("kind") != "state":
            continue
        rp = by_t.get(round(msg["t"], 4))
        if rp is None:
            continue
        dmin = float("inf")
        for o in msg["objects"]:
            p = _xy(o, space)
            if p is None:
                continue
            dmin = min(dmin, math.hypot(p[0] - rp[0], p[1] - rp[1]))
        min_clear = min(min_clear, dmin)
        hit = dmin < spec.radius * 0.5
        if hit and not in_collision:
            collisions += 1
            collision_times.append(round(msg["t"], 3))
        in_collision = hit
    return {"min_clearance": None if min_clear == float("inf") else round(min_clear, 3),
            "collisions": collisions, "collision_times_s": collision_times[:20],
            "collision_rule": f"closer than half the safety radius ({spec.radius * 0.5:g} {result['unit']}) to an object"}


def truth_tracks(video_id: str, class_names: list[str] | None = None) -> dict | None:
    """Synthetic-truth labels as a tracks document, so truth can be streamed like a run."""
    from .ingest import get_video
    from .labels import latest

    lab = latest(video_id)
    if not lab or lab["kind"] != "synthetic-truth":
        return None
    fps = get_video(video_id)["fps"]
    frames = [{"f": int(f), "t": round(int(f) / fps, 4),
               "o": [[*r[:4], 1.0, int(r[4]), int(r[5])] for r in rows]}
              for f, rows in sorted(lab["frames"].items(), key=lambda kv: int(kv[0]))]
    return {"format": "parallax.tracks", "version": 1, "class_names": lab["classes"], "frames": frames}


def track_class(tracks_doc: dict, track_id: int) -> str | None:
    names = tracks_doc["class_names"]
    counts: dict[int, int] = {}
    for fr in tracks_doc["frames"]:
        for o in fr["o"]:
            if int(o[6]) == track_id:
                counts[int(o[5])] = counts.get(int(o[5]), 0) + 1
    return names[max(counts, key=counts.get)] if counts else None


def run_agent(run_id: str, spec: AgentSpec, analysis_id: str | None = None, inject: dict | None = None) -> dict:
    """Clean and (optionally) error-injected runs of the robot, each scored against the reference world."""
    from . import worldstate
    from .geometry import Calibration
    from .measure import get_analysis
    from .runs import get_record, get_tracks

    rec = get_record(run_id)
    tracks = get_tracks(run_id)
    cal = None
    anchor = "bottom_center"
    if analysis_id:
        an = get_analysis(run_id, analysis_id)
        anchor = an["geometry"]["anchor"]
        if an["calibration_check"].get("passed"):
            cal = Calibration.from_dict(an["geometry"]["calibration"])
    if spec.behaviour == "follow":
        if spec.target_id is None:
            raise ValueError("choose a track to follow")
        cls = track_class(tracks, spec.target_id)
        if cls is None:
            raise ValueError(f"track {spec.target_id} is not in this run")
        check_follow_target(cls)
    truth = truth_tracks(rec["video"]["id"])
    reference_name = "the scene generator's truth" if truth else "the clean run"
    ref_doc = truth or tracks

    def stream(doc, injected=None):
        return worldstate.build(doc, rec, cal, anchor, injected)

    clean = simulate(stream(tracks), spec)
    clean["score"] = score_against(clean, stream(ref_doc), spec)
    out = {"run_id": run_id, "reference": reference_name, "clean": clean, "injected": None}
    if inject and any(float(inject.get(k, 0) or 0) > 0 for k in ("drop", "noise_px", "swap")):
        noisy_doc = worldstate.inject_errors(tracks, drop=float(inject.get("drop", 0) or 0),
                                             noise_px=float(inject.get("noise_px", 0) or 0),
                                             swap=float(inject.get("swap", 0) or 0), seed=int(inject.get("seed", 0)))
        noisy = simulate(stream(noisy_doc, inject), spec)
        noisy["score"] = score_against(noisy, stream(ref_doc), spec)
        out["injected"] = noisy
    return out


__all__ = ["AgentSpec", "PrivacyRefusal", "run_agent", "score_against", "simulate"]
