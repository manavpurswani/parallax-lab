import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { useToast } from "../App";
import { Empty, JobProgress, useJob } from "./panels";
import { RecordingStartPanel } from "./RecordingStart";
import type { Ctx } from "./Workspace";

// ---------- export and files ----------

type Gate = { id: string; passed: boolean; detail: string };
type Preview = { gates: Gate[]; would_export: boolean; series: number; problems: string[]; left_out: string[] };

const GATE_NAMES: Record<string, string> = {
  terms: "Source terms allow it",
  measured_error: "Error was measured",
  gaps: "Gaps are marked",
  calibration: "Calibration checked",
};

export function ExportPanel({ ctx }: { ctx: Ctx }) {
  const toast = useToast();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [made, setMade] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [blur, setBlur] = useState(true);
  const annotate = useJob();
  const repro = useJob();
  const run = ctx.run;
  const an = ctx.analysis;

  useEffect(() => {
    setPreview(null);
    setMade(null);
    if (!run || !an) return;
    api.post<Preview>(`/api/runs/${run.run_id}/export/preview`, { analysis_id: an.analysis_id }).then(setPreview).catch((e) => setErr(e.message));
  }, [run?.run_id, an?.analysis_id, ctx.video.recorded_at]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!run) return (
    <>
      {!ctx.video.synthetic && <RecordingStartPanel ctx={ctx} />}
      <Empty>Run detection and tracking first (Run tab).</Empty>
    </>
  );

  const doExport = async () => {
    setErr(null);
    try {
      const doc = await api.post<{ export_id: string }>(`/api/runs/${run.run_id}/export`, { analysis_id: an!.analysis_id });
      setMade(doc.export_id);
      toast("Export written.");
    } catch (e) {
      const ex = e as ApiError;
      if (ex.body?.gates) setPreview((p) => (p ? { ...p, gates: ex.body.gates, would_export: false } : p));
      setErr(ex.message);
    }
  };

  const makeVideo = async () => {
    setErr(null);
    const done = await annotate.start(`/api/runs/${run.run_id}/annotated`, { analysis_id: an?.analysis_id ?? null, blur_people: blur });
    if (done.status === "done") {
      await ctx.selectRun(run.run_id);
      toast("Annotated video ready.");
    } else if (done.status === "error") setErr(done.error);
  };

  const reproduce = async () => {
    setErr(null);
    const done = await repro.start(`/api/runs/${run.run_id}/reproduce`);
    if (done.status === "done") {
      await ctx.selectRun(run.run_id);
      toast(`Reproduction: ${done.result.verdict}.`);
    } else if (done.status === "error") setErr(done.error);
  };

  const rep = run.reproduction;
  const ws = `/api/runs/${run.run_id}/worldstate.ndjson${an ? `?analysis_id=${an.analysis_id}` : ""}`;
  return (
    <>
      {!ctx.video.synthetic && <RecordingStartPanel ctx={ctx} />}
      <section className="stack" aria-labelledby="ex-h">
        <h3 id="ex-h" className="section-label">Export to the evidence store</h3>
        <p className="subtle">An export holds line counts, zone occupancy and speeds with their ranges and full provenance. It never holds images, video or how long anyone stayed.</p>
        {!an ? (
          <Empty>Measure counts first (Counts tab). Exports are built from one analysis.</Empty>
        ) : !preview ? (
          <div className="skeleton" style={{ height: 120 }} aria-busy="true" />
        ) : (
          <>
            <ul className="gates">
              {preview.gates.map((g) => (
                <li key={g.id}>
                  <span className={`chip ${g.passed ? "ok" : "bad"}`}>{g.passed ? "Pass" : "Blocked"}</span>
                  <span><strong>{GATE_NAMES[g.id] || g.id}.</strong> {g.detail}</span>
                </li>
              ))}
            </ul>
            {preview.left_out.length > 0 && <div className="notice info"><div>{preview.left_out.join(" ")}</div></div>}
            {preview.problems.length > 0 && <div className="notice bad"><div>The validator found: {preview.problems.join("; ")}</div></div>}
            <div className="row">
              <button className="btn primary" onClick={doExport} disabled={!preview.would_export}>
                {preview.would_export ? `Export ${preview.series} series` : "Export blocked"}
              </button>
              {made && <a className="btn" href={`/api/exports/${made}.json`} download>Download {made}.json</a>}
              {made && <a className="btn" href={`/api/exports/${made}.json?redact_hardware=true`} download>Copy for sharing, without hardware</a>}
            </div>
          </>
        )}
      </section>

      <section className="stack" aria-labelledby="files-h">
        <h3 id="files-h" className="section-label">Files from this run</h3>
        <div className="row">
          <a className="btn" href={`/api/runs/${run.run_id}/record.json`} download>Run record</a>
          <a className="btn" href={ws} download>World-state stream</a>
        </div>
        <p className="subtle">The world-state stream is one JSON object per line: each frame's objects, positions and velocities{an?.speed_unit === "m/s" ? " in metres" : " in pixels"}, for a robot or a simulator to read.</p>
      </section>

      <section className="stack" aria-labelledby="vid-h">
        <h3 id="vid-h" className="section-label">Annotated video</h3>
        <label className="check">
          <input type="checkbox" checked={blur} onChange={(e) => setBlur(e.target.checked)} /> Blur people in the video
        </label>
        {!blur && <p className="subtle">Only turn this off for footage where everyone filmed agreed to it.</p>}
        {annotate.job ? (
          <JobProgress job={annotate.job} />
        ) : (
          <button className="btn" onClick={makeVideo}>{run.annotated ? "Make it again" : "Make the annotated video"}</button>
        )}
        {run.annotated && !annotate.job && (
          <>
            <video key={run.run_id} src={`/api/runs/${run.run_id}/annotated.mp4`} controls muted playsInline style={{ width: "100%", borderRadius: 8, background: "var(--stage)" }} />
            <a className="btn small" href={`/api/runs/${run.run_id}/annotated.mp4`} download>Download the video</a>
          </>
        )}
      </section>

      <section className="stack" aria-labelledby="rep-h">
        <h3 id="rep-h" className="section-label">Reproduce</h3>
        <p className="subtle">Runs detection again from scratch, ignoring the cache, and compares every box with this run.</p>
        {repro.job ? <JobProgress job={repro.job} /> : <button className="btn" onClick={reproduce}>Reproduce this run</button>}
        {rep && (
          <span className={`chip ${rep.verdict === "reproduced" ? "ok" : rep.verdict === "within tolerance" ? "info" : "bad"}`}>
            {rep.verdict}{rep.byte_identical ? ", identical output" : `, boxes differ by up to ${rep.max_box_deviation_px} px`}
          </span>
        )}
      </section>
      {err && <div className="notice bad" role="alert">{err}</div>}
    </>
  );
}

// ---------- simulated robot ----------

export type RobotView = { trajectory: [number, number, number, string][]; injected: boolean; radiusPx: number; marks: [number, number, string][] };

type Score = { min_clearance: number | null; collisions: number; collision_times_s: number[]; collision_rule: string };
type AgentRun = { reached_goal_at_s: number | null; target_lost_at_s: number | null; path_length: number; replans: number; unit: string; trajectory: RobotView["trajectory"]; score: Score; target_class: string | null };
type AgentResult = { reference: string; clean: AgentRun; injected: AgentRun | null };

const PEOPLE = new Set(["person", "pedestrian", "people", "rider"]);

export function RobotPanel({ ctx }: { ctx: Ctx }) {
  const { video, tracks, tool, setTool } = ctx;
  const W = video.width;
  const H = video.height;
  const [behaviour, setBehaviour] = useState<"avoid" | "wait_cross" | "follow">("avoid");
  const [start, setStart] = useState<[number, number]>([Math.round(W * 0.05), Math.round(H * 0.5)]);
  const [goal, setGoal] = useState<[number, number]>([Math.round(W * 0.95), Math.round(H * 0.5)]);
  const [corridor, setCorridor] = useState<[number, number][] | null>(null);
  const [target, setTarget] = useState<number | "">("");
  const [speed, setSpeed] = useState(Math.round(W / 8));
  const [radius, setRadius] = useState(Math.round(Math.min(W, H) / 9));
  const [inject, setInject] = useState({ drop: 0, noise_px: 0, swap: 0 });
  const [res, setRes] = useState<AgentResult | null>(null);
  const [view, setView] = useState<"clean" | "injected">("clean");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // non-person tracks only: the robot never follows a person
  const candidates = useMemo(() => {
    if (!tracks) return { ok: [] as { id: number; cls: string }[], people: 0 };
    const cls = new Map<number, Map<number, number>>();
    for (const fr of tracks.frames) for (const o of fr.o) {
      const m = cls.get(o[6]) || new Map();
      m.set(o[5], (m.get(o[5]) || 0) + 1);
      cls.set(o[6], m);
    }
    const all = [...cls.entries()].map(([id, m]) => ({ id, cls: tracks.class_names[[...m.entries()].sort((a, b) => b[1] - a[1])[0][0]] }));
    return { ok: all.filter((t) => !PEOPLE.has(t.cls)), people: all.filter((t) => PEOPLE.has(t.cls)).length };
  }, [tracks]);

  useEffect(() => {
    const onPoint = (e: Event) => {
      const { which, p } = (e as CustomEvent).detail;
      if (which === "robot-start") setStart(p);
      else setGoal(p);
    };
    const onCorr = (e: Event) => setCorridor((e as CustomEvent).detail);
    window.addEventListener("parallax-robot-point", onPoint);
    window.addEventListener("parallax-corridor", onCorr);
    return () => {
      window.removeEventListener("parallax-robot-point", onPoint);
      window.removeEventListener("parallax-corridor", onCorr);
    };
  }, []);

  // show the chosen points on the video before running
  useEffect(() => {
    const r = view === "injected" && res?.injected ? res.injected : res?.clean;
    const marks: RobotView["marks"] = [[start[0], start[1], "start"]];
    if (behaviour !== "follow") marks.push([goal[0], goal[1], "goal"]);
    (corridor || []).forEach(([x, y], i) => marks.push([x, y, i === 0 ? "crossing" : ""]));
    ctx.setRobot({ trajectory: r?.trajectory || [[0, start[0], start[1], "moving"]], injected: view === "injected" && !!res?.injected, radiusPx: radius, marks });
  }, [start, goal, corridor, behaviour, res, view, radius]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!ctx.run || !tracks) return <Empty>Run detection and tracking first (Run tab). The robot reads that run's world-state stream.</Empty>;

  const go = async () => {
    setErr(null);
    setBusy(true);
    const spec: Record<string, unknown> = { behaviour, start, speed, radius, lookahead_s: 1.0 };
    if (behaviour !== "follow") spec.goal = goal;
    if (behaviour === "wait_cross") spec.corridor = corridor;
    if (behaviour === "follow") spec.target_id = target === "" ? null : target;
    try {
      const r = await api.post<AgentResult>(`/api/runs/${ctx.run!.run_id}/agent`, { spec, inject: { ...inject, drop: inject.drop / 100, swap: inject.swap / 100, seed: 0 } });
      setRes(r);
      setView("clean");
      ctx.seek(ctx.run!.video.frame_range[0]);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const pick = (k: "robot-start" | "robot-goal") => setTool(tool.kind === k ? { kind: "none" } : { kind: k });
  const needCorridor = behaviour === "wait_cross" && !(corridor && corridor.length >= 3);
  const needTarget = behaviour === "follow" && target === "";

  return (
    <>
      <p className="subtle">A point robot drives through the scene using only this run's tracks. Compare a clean stream with one where you add tracking errors, and see how much worse it gets.</p>
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="section-label">Behaviour</legend>
        <label className="check"><input type="radio" name="beh" checked={behaviour === "avoid"} onChange={() => setBehaviour("avoid")} /> Reach the goal, avoiding everything</label>
        <label className="check"><input type="radio" name="beh" checked={behaviour === "wait_cross"} onChange={() => setBehaviour("wait_cross")} /> Wait until a crossing is clear, then go</label>
        <label className="check"><input type="radio" name="beh" checked={behaviour === "follow"} onChange={() => setBehaviour("follow")} /> Follow a vehicle, animal or object</label>
      </fieldset>
      <div className="tool-row">
        <button className="btn" aria-pressed={tool.kind === "robot-start"} onClick={() => pick("robot-start")}>Set start</button>
        {behaviour !== "follow" && <button className="btn" aria-pressed={tool.kind === "robot-goal"} onClick={() => pick("robot-goal")}>Set goal</button>}
        {behaviour === "wait_cross" && (
          <button className="btn" aria-pressed={tool.kind === "corridor"} onClick={() => setTool(tool.kind === "corridor" ? { kind: "none" } : { kind: "corridor", points: [] })}>Draw the crossing</button>
        )}
      </div>
      {behaviour === "follow" && (
        <>
          <label className="field">
            Object to follow
            <select value={target} onChange={(e) => setTarget(e.target.value === "" ? "" : Number(e.target.value))}>
              <option value="">Choose a track</option>
              {candidates.ok.map((t) => <option key={t.id} value={t.id}>#{t.id} {t.cls}</option>)}
            </select>
          </label>
          <div className="notice info">
            <div>The robot will not follow a person. People are still seen and avoided as obstacles.{candidates.people > 0 && ` ${candidates.people} person track${candidates.people > 1 ? "s are" : " is"} left out of this list.`}</div>
          </div>
        </>
      )}
      <div className="grid2">
        <label className="field">Speed (px/s)<input type="number" min={1} value={speed} onChange={(e) => setSpeed(Number(e.target.value))} /></label>
        <label className="field">Safety radius (px)<input type="number" min={1} value={radius} onChange={(e) => setRadius(Number(e.target.value))} /></label>
      </div>
      <details>
        <summary>Add tracking errors {inject.drop || inject.noise_px || inject.swap ? "(on)" : "(off)"}</summary>
        <div className="stack" style={{ marginTop: 8 }}>
          <Slider label="Drop detections" unit="%" max={90} value={inject.drop} onChange={(v) => setInject({ ...inject, drop: v })} />
          <Slider label="Position noise" unit="px" max={40} value={inject.noise_px} onChange={(v) => setInject({ ...inject, noise_px: v })} />
          <Slider label="Swap identities" unit="%" max={50} value={inject.swap} onChange={(v) => setInject({ ...inject, swap: v })} />
        </div>
      </details>
      {err && <div className="notice bad" role="alert">{err}</div>}
      <button className="btn primary" onClick={go} disabled={busy || needCorridor || needTarget}>{busy ? "Driving…" : "Drive the robot"}</button>
      {needCorridor && <p className="subtle">Draw the crossing area first.</p>}
      {res && (
        <>
          <p className="subtle">Scored against {res.reference}. Play the video to watch the path.</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th></th><th className="n">Clean</th>{res.injected && <th className="n">With errors</th>}</tr></thead>
              <tbody>
                <Row k="Reached goal" f={(r) => (r.reached_goal_at_s == null ? "no" : `${r.reached_goal_at_s.toFixed(1)} s`)} res={res} />
                <Row k="Collisions" f={(r) => String(r.score.collisions)} res={res} />
                <Row k="Closest approach" f={(r) => (r.score.min_clearance == null ? "n/a" : `${r.score.min_clearance.toFixed(1)} ${r.unit}`)} res={res} />
                <Row k="Path length" f={(r) => `${r.path_length.toFixed(0)} ${r.unit}`} res={res} />
                <Row k="Replans" f={(r) => String(r.replans)} res={res} />
              </tbody>
            </table>
          </div>
          <p className="subtle">A collision means {res.clean.score.collision_rule}.</p>
          {res.injected && (
            <div className="row" role="group" aria-label="Path shown on the video">
              <button className="btn small" aria-pressed={view === "clean"} onClick={() => setView("clean")}>Show clean path</button>
              <button className="btn small" aria-pressed={view === "injected"} onClick={() => setView("injected")}>Show path with errors</button>
            </div>
          )}
        </>
      )}
    </>
  );
}

function Row({ k, f, res }: { k: string; f: (r: AgentRun) => string; res: AgentResult }) {
  return (
    <tr>
      <td>{k}</td>
      <td className="n">{f(res.clean)}</td>
      {res.injected && <td className="n">{f(res.injected)}</td>}
    </tr>
  );
}

function Slider({ label, unit, max, value, onChange }: { label: string; unit: string; max: number; value: number; onChange: (v: number) => void }) {
  return (
    <label className="field">
      <span className="row" style={{ justifyContent: "space-between" }}>{label}<span className="num">{value} {unit}</span></span>
      <input type="range" min={0} max={max} step={1} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </label>
  );
}
