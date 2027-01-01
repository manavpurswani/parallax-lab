import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { api, fmt, waitForJob, type Analysis, type Geometry, type Job, type ModelCard, type OccPoint, type Occupancy, type RunRecord, type TrackerInfo } from "../api";
import { useToast } from "../App";
import type { Ctx } from "./Workspace";

// ---------- shared bits ----------

export function useJob() {
  const [job, setJob] = useState<Job | null>(null);
  const signal = useRef({ cancelled: false });
  const start = async (path: string, body?: unknown): Promise<Job> => {
    signal.current = { cancelled: false };
    const first = await api.post<Job>(path, body);
    setJob(first);
    const done = await waitForJob(first.id, setJob, signal.current);
    setJob(null);
    return done;
  };
  const cancel = () => (signal.current.cancelled = true);
  return { job, start, cancel, busy: !!job };
}

export function JobProgress({ job, onCancel }: { job: Job; onCancel?: () => void }) {
  return (
    <div className="stack" style={{ gap: 6 }} role="status" aria-live="polite">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="subtle">{job.message || "Starting…"}</span>
        <span className="num subtle">{Math.round(job.progress * 100)}%</span>
      </div>
      <div className="progress" aria-hidden="true">
        <motion.div initial={false} animate={{ scaleX: Math.max(0.02, job.progress) }} transition={{ duration: 0.2, ease: "easeOut" }} />
      </div>
      {onCancel && (
        <button className="btn small" onClick={onCancel}>Stop</button>
      )}
    </div>
  );
}

export function StatusChip({ status }: { status: string }) {
  const tone = status === "validated" ? "ok" : status === "validated elsewhere" ? "info" : "warn";
  const text = status === "validated" ? "Validated on this clip" : status === "validated elsewhere" ? "Validated on other clips" : "Unvalidated";
  const title =
    status === "validated"
      ? "Compared against labels on this clip; the range comes from the measured error."
      : status === "validated elsewhere"
        ? "No labels on this clip. The range uses the error this model and tracker showed on other labelled clips."
        : "No labelled clip has measured this setup's error yet. Treat the number as a guess.";
  return <span className={`chip ${tone}`} title={title}>{text}</span>;
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="notice info">{children}</div>;
}

// ---------- Run ----------

export function RunPanel({ ctx }: { ctx: Ctx }) {
  const toast = useToast();
  const [models, setModels] = useState<ModelCard[] | null>(null);
  const [trackers, setTrackers] = useState<TrackerInfo[] | null>(null);
  const [modelId, setModelId] = useState<string>("");
  const [tracker, setTracker] = useState("bytetrack");
  const [settings, setSettings] = useState<Record<string, unknown>>({});
  const [threshold, setThreshold] = useState(0.3);
  const [classes, setClasses] = useState("");
  const [device, setDevice] = useState("auto");
  const [range, setRange] = useState<[string, string]>(["", ""]);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const { job, start, cancel } = useJob();

  useEffect(() => {
    Promise.all([api.get<ModelCard[]>("/api/models"), api.get<TrackerInfo[]>("/api/trackers")])
      .then(([m, t]) => {
        const rank = (c: ModelCard) => ["blob-synthetic", "rfdetr-nano", "rfdetr-small", "rfdetr-medium", "rfdetr-large"].indexOf(c.id) + 1 || 99;
        m.sort((a, b) => rank(a) - rank(b));
        setModels(m);
        setTrackers(t);
        const pick = ctx.video.synthetic ? m.find((c) => c.id === "blob-synthetic") : m.find((c) => c.available && c.id !== "blob-synthetic");
        setModelId((pick || m.find((c) => c.available) || m[0]).id);
      })
      .catch((e) => setErr(e.message));
  }, [ctx.video.synthetic]);

  const card = models?.find((m) => m.id === modelId);
  const tr = trackers?.find((t) => t.id === tracker);

  const go = async () => {
    setErr(null);
    const spec: Record<string, unknown> = { video_id: ctx.video.id, model_id: modelId, tracker, tracker_settings: settings, threshold, device, note };
    const cls = classes.split(",").map((s) => s.trim()).filter(Boolean);
    if (cls.length) spec.classes = cls;
    if (range[0]) spec.frame_start = Number(range[0]);
    if (range[1]) spec.frame_end = Number(range[1]);
    try {
      const done = await start("/api/runs", spec);
      if (done.status === "done") {
        const rec = done.result as RunRecord;
        await ctx.reloadRuns();
        await ctx.selectRun(rec.run_id);
        toast(`Run finished: ${rec.summary.tracks} tracks.`);
      } else if (done.status === "error") setErr(done.error);
      else toast("Run stopped.");
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const remove = async (id: string) => {
    if (!confirm("Delete this run and everything computed from it?")) return;
    await api.del(`/api/runs/${id}`);
    if (ctx.run?.run_id === id) await ctx.selectRun(null);
    await ctx.reloadRuns();
  };

  if (!models || !trackers) return err ? <div className="notice bad" role="alert">{err}</div> : <div className="skeleton" style={{ height: 280 }} aria-busy="true" />;

  return (
    <>
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="section-label">Detection model</legend>
        <div className="stack" style={{ gap: 6 }}>
          {models.map((m) => (
            <label key={m.id} className={`model-opt ${m.id === modelId ? "on" : ""} ${m.available ? "" : "off"}`}>
              <input type="radio" name="model" value={m.id} checked={m.id === modelId} onChange={() => setModelId(m.id)} />
              <span className="stack" style={{ gap: 3 }}>
                <span className="row" style={{ gap: 6 }}>
                  <strong>{m.name}</strong>
                  <span className={`chip ${m.license_flag ? "warn" : "plain"}`} title={m.license_note}>{m.license}</span>
                  {m.measured?.fps_mps && <span className="chip plain num" title={m.measured.source}>{Math.round(m.measured.fps_mps)} fps on M4 Pro</span>}
                  {!m.available && <span className="chip bad">Not installed</span>}
                </span>
                {m.id === modelId && <span className="subtle">{m.summary}</span>}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {card && !card.available && (
        <div className="notice warn">
          <div>
            {card.name} cannot run here: {card.reason} The lab will not switch to another model for you.
            {card.install && <div style={{ marginTop: 6 }}><code>{card.install}</code></div>}
          </div>
        </div>
      )}
      {card?.license_flag && <div className="notice warn">{card.license_flag}</div>}
      {card && card.weaknesses.length > 0 && (
        <details>
          <summary>Known weaknesses of {card.name}</summary>
          <ul>{card.weaknesses.map((w) => <li key={w}>{w}</li>)}</ul>
        </details>
      )}

      <label className="field">
        Tracker
        <select value={tracker} onChange={(e) => { setTracker(e.target.value); setSettings({}); }}>
          {trackers.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        {tr && <span className="hint">{tr.summary} ({tr.library}, {tr.license})</span>}
      </label>
      {tr && tr.settings.length > 0 && (
        <details>
          <summary>Tracker settings ({Object.keys(settings).length ? `${Object.keys(settings).length} changed` : "defaults"})</summary>
          <div className="grid2" style={{ marginTop: 8 }}>
            {tr.settings.map((s) => (
              <label key={s.name} className="field">
                <span className="mono-label">{s.name}</span>
                {s.type === "bool" ? (
                  <input type="checkbox" checked={Boolean(settings[s.name] ?? s.default)} onChange={(e) => setSettings({ ...settings, [s.name]: e.target.checked })} />
                ) : (
                  <input
                    type={s.type === "str" ? "text" : "number"}
                    step={s.type === "float" ? "any" : 1}
                    value={String(settings[s.name] ?? s.default ?? "")}
                    onChange={(e) => {
                      const v = s.type === "str" ? e.target.value : Number(e.target.value);
                      const next = { ...settings, [s.name]: v };
                      if (v === s.default) delete next[s.name];
                      setSettings(next);
                    }}
                  />
                )}
              </label>
            ))}
          </div>
        </details>
      )}

      <label className="field">
        <span className="row" style={{ justifyContent: "space-between" }}>Confidence threshold <span className="num">{threshold.toFixed(2)}</span></span>
        <input type="range" min={0.05} max={0.95} step={0.05} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
        <span className="hint">Lower finds more objects and more false ones. Changing it reuses cached detections, so the next run is fast.</span>
      </label>

      <details>
        <summary>More options</summary>
        <div className="stack" style={{ marginTop: 8 }}>
          <label className="field">
            Only these classes
            <input value={classes} onChange={(e) => setClasses(e.target.value)} placeholder="car, bus, bicycle" />
            <span className="hint">Comma separated. Leave empty for all classes the model knows.</span>
          </label>
          <div className="grid2">
            <label className="field">From frame<input type="number" min={0} value={range[0]} onChange={(e) => setRange([e.target.value, range[1]])} placeholder="0" /></label>
            <label className="field">To frame<input type="number" min={1} value={range[1]} onChange={(e) => setRange([range[0], e.target.value])} placeholder={String(ctx.video.frame_count)} /></label>
          </div>
          <label className="field">
            Device
            <select value={device} onChange={(e) => setDevice(e.target.value)}>
              <option value="auto">Automatic (GPU if there is one)</option>
              <option value="mps">Apple GPU (MPS)</option>
              <option value="cuda">NVIDIA GPU (CUDA)</option>
              <option value="cpu">CPU</option>
            </select>
            <span className="hint">If the device you pick is missing, the run stops instead of quietly using another.</span>
          </label>
          <label className="field">Note<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="What are you testing?" /></label>
        </div>
      </details>

      {err && <div className="notice bad" role="alert">{err}</div>}
      {job ? (
        <JobProgress job={job} onCancel={cancel} />
      ) : (
        <button className="btn primary" onClick={go} disabled={!card?.available}>Run detection and tracking</button>
      )}

      <div>
        <h3 className="section-label">Runs on this clip</h3>
        {ctx.runs.length === 0 ? (
          <p className="subtle">No runs yet. Pick a model and press run.</p>
        ) : (
          <ul className="run-list">
            {ctx.runs.map((r) => (
              <li key={r.run_id} className={ctx.run?.run_id === r.run_id ? "on" : ""}>
                <button className="run-pick" onClick={() => ctx.selectRun(r.run_id)} aria-pressed={ctx.run?.run_id === r.run_id}>
                  <span><strong>{r.model_name}</strong> + {r.tracker_name} at {r.threshold}</span>
                  <span className="subtle num">
                    {r.summary.tracks} tracks · {r.timing.pipeline_fps ? `${r.timing.pipeline_fps} fps` : "fps n/a"}
                    {r.timing.detections_from_cache ? " (cached detections)" : ""} · {fmt.date(r.created_at)}
                  </span>
                  {r.note && <span className="subtle">{r.note}</span>}
                </button>
                <button className="btn ghost small danger" onClick={() => remove(r.run_id)} aria-label={`Delete run ${r.run_id}`}>Delete</button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {ctx.run && <RunSummary run={ctx.run} />}
    </>
  );
}

function RunSummary({ run }: { run: RunRecord }) {
  const s = run.summary;
  return (
    <details>
      <summary>Run record {run.run_id}</summary>
      <dl className="kv" style={{ marginTop: 8 }}>
        <dt>Model</dt><dd>{run.model.name} {run.model.version} on {run.model.device}</dd>
        <dt>Weights</dt><dd className="num">{run.model.weights_sha256 ? `${run.model.weights_sha256.slice(0, 16)}…` : "none (rule-based)"}</dd>
        <dt>Tracker</dt><dd>{run.tracker.name} {run.tracker.version}</dd>
        <dt>Frames</dt><dd className="num">{run.video.frame_range[0]} to {run.video.frame_range[1]}</dd>
        <dt>Speed</dt><dd className="num">detect {run.timing.detect_fps ?? "n/a"} fps · whole run {run.timing.pipeline_fps ?? "n/a"} fps</dd>
        <dt>Tracks</dt><dd>{s.tracks} ({Object.entries(s.tracks_by_class).map(([c, n]) => `${n} ${c}`).join(", ") || "none"})</dd>
        <dt>Warnings</dt><dd>{s.short_tracks} short tracks · {s.class_flips} class flips</dd>
        <dt>Code</dt><dd className="num">{run.code.commit ? run.code.commit.slice(0, 10) : "not a git checkout"}{run.code.uncommitted_changes_in_src ? " with uncommitted changes" : ""}</dd>
        <dt>Hardware</dt><dd>{run.hardware.chip}{run.hardware.memory_gb ? `, ${run.hardware.memory_gb} GB` : ""}</dd>
      </dl>
    </details>
  );
}

// ---------- Lines, zones, calibration ----------

export function DrawPanel({ ctx }: { ctx: Ctx }) {
  const { geometry: g, setGeometry, tool, setTool, video } = ctx;
  const [pendingCal, setPendingCal] = useState<[number, number][] | null>(null);
  const [size, setSize] = useState<[string, string]>(["", ""]);
  const [checkPts, setCheckPts] = useState<[number, number][] | null>(null);
  const [checkDist, setCheckDist] = useState("");
  const [calInfo, setCalInfo] = useState<{ reprojection_error_m: number; check: any } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const onCal = (e: Event) => setPendingCal((e as CustomEvent).detail);
    const onCheck = (e: Event) => setCheckPts((e as CustomEvent).detail);
    window.addEventListener("parallax-calib", onCal);
    window.addEventListener("parallax-check", onCheck);
    return () => {
      window.removeEventListener("parallax-calib", onCal);
      window.removeEventListener("parallax-check", onCheck);
    };
  }, []);

  const applyCal = async (cal: NonNullable<Geometry["calibration"]>) => {
    setErr(null);
    try {
      const r = await api.post<{ reprojection_error_m: number; check: any; grid: number[][][] }>("/api/calibration/check", cal);
      setCalInfo(r);
      setGeometry((prev) => ({ ...prev, calibration: cal, _grid: r.grid } as Geometry));
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const saveRect = () => {
    const w = Number(size[0]);
    const d = Number(size[1]);
    if (!pendingCal || !(w > 0) || !(d > 0)) return setErr("Enter the rectangle's width and depth in metres.");
    applyCal({ image_px: pendingCal, ground_m: [[0, 0], [w, 0], [w, d], [0, d]], check: null });
    setPendingCal(null);
  };

  const saveCheck = () => {
    const dist = Number(checkDist);
    if (!checkPts || !g.calibration || !(dist > 0)) return setErr("Enter the true distance in metres.");
    applyCal({ ...g.calibration, check: { a_px: checkPts[0], b_px: checkPts[1], distance_m: dist } });
    setCheckPts(null);
  };

  const sceneMarkers = () => {
    const c = video.synthetic!.calibration;
    applyCal({ image_px: c.image_px, ground_m: c.ground_m, check: null });
  };
  const sceneCheck = () => {
    const c = video.synthetic!.calibration;
    const d = Math.hypot(c.ground_m[1][0] - c.ground_m[0][0], c.ground_m[1][1] - c.ground_m[0][1]);
    applyCal({ ...g.calibration!, check: { a_px: c.image_px[0], b_px: c.image_px[1], distance_m: Math.round(d * 1000) / 1000 } });
  };

  useEffect(() => {
    if (g.calibration && !calInfo) applyCal(g.calibration);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const pick = (t: Ctx["tool"]) => setTool(tool.kind === t.kind ? { kind: "none" } : t);
  const check = calInfo?.check;

  return (
    <>
      <div className="tool-row" role="toolbar" aria-label="Drawing tools">
        <button className="btn" aria-pressed={tool.kind === "line"} onClick={() => pick({ kind: "line" })}>Draw a line</button>
        <button className="btn" aria-pressed={tool.kind === "zone"} onClick={() => pick({ kind: "zone", points: [] })}>Draw a zone</button>
      </div>
      {tool.kind === "zone" && tool.points.length >= 3 && (
        <button className="btn small" onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }))}>Close the zone ({tool.points.length} corners)</button>
      )}

      <div>
        <h3 className="section-label">Counting lines</h3>
        {g.lines.length === 0 && <p className="subtle">None yet. Objects are counted when their anchor point crosses a line.</p>}
        {g.lines.map((l) => (
          <div key={l.id} className="row item-row">
            <input aria-label={`Name of line ${l.id}`} value={l.name} onChange={(e) => setGeometry((p) => ({ ...p, lines: p.lines.map((x) => (x.id === l.id ? { ...x, name: e.target.value } : x)) }))} style={{ flex: 1, minWidth: 120 }} />
            <button className="btn small" onClick={() => setGeometry((p) => ({ ...p, lines: p.lines.map((x) => (x.id === l.id ? { ...x, a: x.b, b: x.a } : x)) }))} title="Swap which side counts as in">Flip in and out</button>
            <button className="btn small ghost danger" onClick={() => setGeometry((p) => ({ ...p, lines: p.lines.filter((x) => x.id !== l.id) }))} aria-label={`Delete ${l.name}`}>Delete</button>
          </div>
        ))}
      </div>
      <div>
        <h3 className="section-label">Zones</h3>
        {g.zones.length === 0 && <p className="subtle">None yet. A zone measures how many objects are inside it and how long they stay.</p>}
        {g.zones.map((z) => (
          <div key={z.id} className="row item-row">
            <input aria-label={`Name of zone ${z.id}`} value={z.name} onChange={(e) => setGeometry((p) => ({ ...p, zones: p.zones.map((x) => (x.id === z.id ? { ...x, name: e.target.value } : x)) }))} style={{ flex: 1, minWidth: 120 }} />
            <span className="subtle num">{z.polygon.length} corners</span>
            <button className="btn small ghost danger" onClick={() => setGeometry((p) => ({ ...p, zones: p.zones.filter((x) => x.id !== z.id) }))} aria-label={`Delete ${z.name}`}>Delete</button>
          </div>
        ))}
      </div>

      <div className="grid2">
        <label className="field">
          Point that counts
          <select value={g.anchor} onChange={(e) => setGeometry((p) => ({ ...p, anchor: e.target.value as Geometry["anchor"] }))}>
            <option value="bottom_center">Bottom centre of the box (feet, wheels)</option>
            <option value="center">Centre of the box</option>
          </select>
        </label>
        <label className="field">
          Count each object
          <select value={g.count_rule ?? "once_per_track"} onChange={(e) => setGeometry((p) => ({ ...p, count_rule: e.target.value as Geometry["count_rule"] }))}>
            <option value="once_per_track">Once per line, in the direction it ended up going</option>
            <option value="every_crossing">Every time it changes side, even jitter</option>
          </select>
        </label>
        <label className="field">
          Count per
          <select value={g.bucket_s} onChange={(e) => setGeometry((p) => ({ ...p, bucket_s: Number(e.target.value) }))}>
            {[5, 10, 30, 60, 300, 900].map((s) => <option key={s} value={s}>{s < 60 ? `${s} seconds` : `${s / 60} min`}</option>)}
          </select>
        </label>
      </div>

      <div className="stack">
        <h3 className="section-label">Calibration (for metres and speeds)</h3>
        <p className="subtle">Without it, positions and speeds stay in pixels and say so. Mark a rectangle on the ground whose size you know, such as a parking bay or floor tiles.</p>
        <div className="tool-row">
          <button className="btn" aria-pressed={tool.kind === "calib"} onClick={() => { setPendingCal(null); pick({ kind: "calib", points: [] }); }}>Mark 4 ground points</button>
          {video.synthetic && <button className="btn" onClick={sceneMarkers}>Use the scene's markers</button>}
          {g.calibration && <button className="btn ghost danger" onClick={() => { setGeometry((p) => ({ ...p, calibration: null, _grid: undefined } as Geometry)); setCalInfo(null); }}>Remove</button>}
        </div>
        {pendingCal && (
          <div className="card flat stack">
            <span>Size of that rectangle. Point 1 to 2 is the width, 2 to 3 the depth.</span>
            <div className="grid2">
              <label className="field">Width (m)<input type="number" step="any" min={0} value={size[0]} onChange={(e) => setSize([e.target.value, size[1]])} /></label>
              <label className="field">Depth (m)<input type="number" step="any" min={0} value={size[1]} onChange={(e) => setSize([size[0], e.target.value])} /></label>
            </div>
            <button className="btn primary" onClick={saveRect}>Use these points</button>
          </div>
        )}
        {g.calibration && calInfo && (
          <div className="stack" style={{ gap: 8 }}>
            <div className="row">
              {check?.status === "checked" ? (
                <span className={`chip ${check.passed ? "ok" : "bad"}`}>
                  {check.passed ? "Check passed" : "Check failed"}: measured {check.measured_m} m, true {check.true_m} m ({fmt.pct(check.relative_error)})
                </span>
              ) : (
                <span className="chip warn">Not checked yet: speeds stay in pixels</span>
              )}
              <span className="subtle num">fit error {calInfo.reprojection_error_m} m</span>
            </div>
            <div className="tool-row">
              <button className="btn" aria-pressed={tool.kind === "check"} onClick={() => { setCheckPts(null); pick({ kind: "check", points: [] }); }}>Check with a known distance</button>
              {video.synthetic && <button className="btn" onClick={sceneCheck}>Check with markers 1 and 2</button>}
            </div>
            {video.synthetic && <p className="subtle">Markers 1 and 2 only confirm the points went in right. On real footage, check with a distance you did not use to calibrate.</p>}
            {checkPts && (
              <div className="card flat stack">
                <label className="field">True distance between A and B (m)<input type="number" step="any" min={0} value={checkDist} onChange={(e) => setCheckDist(e.target.value)} /></label>
                <button className="btn primary" onClick={saveCheck}>Check</button>
              </div>
            )}
          </div>
        )}
        {err && <div className="notice bad" role="alert">{err}</div>}
      </div>
      <p className="subtle">Lines and zones are saved in this browser for this clip. They are applied when you measure on the Counts tab.</p>
    </>
  );
}

// ---------- Counts ----------

export function CountsPanel({ ctx }: { ctx: Ctx }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const a = ctx.analysis;

  if (!ctx.run) return <Empty>Run detection and tracking first (Run tab).</Empty>;

  const measure = async () => {
    setBusy(true);
    setErr(null);
    try {
      const { _grid, ...geo } = ctx.geometry as Geometry & { _grid?: unknown };
      void _grid;
      const res = await api.post<Analysis>(`/api/runs/${ctx.run!.run_id}/analyses`, geo);
      ctx.setAnalysis(res);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const nothingDrawn = !ctx.geometry.lines.length && !ctx.geometry.zones.length;
  return (
    <>
      <div className="row">
        <button className="btn primary" onClick={measure} disabled={busy || nothingDrawn}>{busy ? "Measuring…" : a ? "Measure again" : "Measure"}</button>
        {nothingDrawn && <button className="btn" onClick={() => ctx.setTab("draw")}>Draw a line or zone first</button>}
      </div>
      {err && <div className="notice bad" role="alert">{err}</div>}
      {!a ? (
        <p className="subtle">Counts line crossings, time spent in zones and speeds, each with a range that comes from measured error.</p>
      ) : (
        <AnalysisView a={a} ctx={ctx} />
      )}
    </>
  );
}

// time-weighted average over the whole clip, from the per-bucket means
function clipAverage(pts: OccPoint[], key: "value" | "low" | "high" | "true"): number | null {
  let num = 0;
  let den = 0;
  for (const p of pts) {
    const v = p[key];
    if (v == null || p.seconds <= 0) continue;
    num += v * p.seconds;
    den += p.seconds;
  }
  return den ? num / den : null;
}

function OccupancyTable({ occ }: { occ: Occupancy[] }) {
  const n = (v: number | null) => (v == null ? "n/a" : v.toFixed(2));
  const hasTruth = occ.some((o) => o.points.some((p) => p.true != null));
  const unmeasured = occ.filter((o) => o.status === "unvalidated").map((o) => o.class);
  return (
    <div className="table-wrap">
      <table>
        <caption className="subtle" style={{ textAlign: "left", captionSide: "top", paddingBottom: 6 }}>
          Objects inside on average, weighted by time. Exports carry this, never individual stays.
        </caption>
        <thead><tr><th>Class</th><th className="n">Inside</th><th className="n">Range</th>{hasTruth && <th className="n">True</th>}</tr></thead>
        <tbody>
          {occ.map((o) => (
            <tr key={o.class}>
              <td>{o.class}</td>
              <td className="n">{n(clipAverage(o.points, "value"))}</td>
              <td className="n" style={{ whiteSpace: "nowrap" }}>{o.error ? `${n(clipAverage(o.points, "low"))} to ${n(clipAverage(o.points, "high"))}` : "not measured"}</td>
              {hasTruth && <td className="n">{n(clipAverage(o.points, "true"))}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {unmeasured.length > 0 && <p className="subtle">No measured error yet for {unmeasured.join(", ")}, so exports leave {unmeasured.length > 1 ? "them" : "it"} out.</p>}
    </div>
  );
}

function AnalysisView({ a, ctx }: { a: Analysis; ctx: Ctx }) {
  const pooled = a.validation.pooled;
  return (
    <>
      {a.condition_flags.length > 0 && <div className="notice warn">Footage conditions that make counts less reliable: {a.condition_flags.join(", ")}.</div>}
      {a.lines.map((l) => (
        <section key={l.line.id} className="card flat stack" aria-label={l.line.name}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>{l.line.name}</strong>
            <StatusChip status={l.status} />
          </div>
          <div className="row" style={{ alignItems: "baseline", gap: 14 }}>
            <span className="big">{l.total}</span>
            <span className="range">range {l.low} to {l.high}</span>
            {l.true_total != null && <span className="range">true {l.true_total}</span>}
          </div>
          {l.true_within_range === false && <div className="notice bad">The true count is outside the range. The error model for this setup is too optimistic here.</div>}
          {(l.public_reference ?? []).map((r) => (
            <p key={r.dataset} className="subtle">
              For reference only: on {r.dataset_name} ({r.sequences} public clips with known counts), this model and tracker counted {fmt.signedPct(r.relative_error)} against the truth overall
              {r.interval_95 ? ` (95% interval ${fmt.signedPct(r.interval_95[0])} to ${fmt.signedPct(r.interval_95[1])}${r.interval_rough ? ", rough: few clips" : ""})` : ""}, and a single line was off by {fmt.pct(r.mean_abs_relative_error_per_line, 0)} on average. The quick range above held the truth on {fmt.pct(r.quick_range_covered_truth, 0)} of lines.
              {r.low != null && ` If your footage behaves like that, 9 in 10 single lines would put the true ${r.classes.join(", ")} count between ${r.low} and ${r.high ?? "?"}.`}
              {!r.settings_match && ` That benchmark used a different ${r.mismatch.join(" and ")}, so it gives no range here.`} Label a minute of your own footage to replace this with a measured range.
            </p>
          ))}
          {l.near_line_track_ends > 0 && (
            <p className="subtle">{l.near_line_track_ends} track{l.near_line_track_ends > 1 ? "s" : ""} ended close to the line without crossing. That is a common way to miss a count.</p>
          )}
          <div className="table-wrap">
            <table>
              <thead><tr><th>Class</th><th>Direction</th><th className="n">Count</th><th className="n">True</th></tr></thead>
              <tbody>
                {l.series.map((s) => (
                  <tr key={`${s.class}-${s.direction}`}>
                    <td>{s.class}</td><td>{s.direction}</td><td className="n">{s.total}</td><td className="n">{s.true_total ?? "n/a"}</td>
                  </tr>
                ))}
                {l.series.length === 0 && <tr><td colSpan={4} className="subtle">Nothing crossed this line.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      {pooled && (
        <p className="subtle">
          Error measured on {pooled.checks} other labelled clip{pooled.checks > 1 ? "s" : ""} ({pooled.true_events} true crossings): {fmt.pct(pooled.relative_error_min)} to {fmt.pct(pooled.relative_error_max)}.
        </p>
      )}
      {a.zones.map((z) => (
        <section key={z.zone.id} className="card flat stack" aria-label={z.zone.name}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>{z.zone.name}</strong>
            <StatusChip status={z.status} />
          </div>
          <div className="row" style={{ gap: 14, alignItems: "baseline" }}>
            <span className="big">{z.mean_dwell_s == null ? "n/a" : fmt.dur(z.mean_dwell_s)}</span>
            <span className="range">mean stay · {z.complete_stays} complete, {z.partial_stays} cut off</span>
          </div>
          {z.occupancy_by_class && z.occupancy_by_class.length > 0 && <OccupancyTable occ={z.occupancy_by_class} />}
          {z.stays.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Track</th><th>Class</th><th className="n">Stay</th><th className="n">Range</th></tr></thead>
                <tbody>
                  {z.stays.slice(0, 50).map((s, i) => (
                    <tr key={i}>
                      <td><button className="link" onClick={() => ctx.seek(s.enter_frame)}>#{s.track}</button></td>
                      <td>{s.class}</td>
                      <td className="n">{s.dwell_s.toFixed(2)} s{s.partial ? "*" : ""}</td>
                      <td className="n">{s.low_s.toFixed(2)} to {s.high_s.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {z.partial_stays > 0 && <p className="subtle">* cut off by the start or end of the clip, or by a lost track, so the true stay is longer.</p>}
            </div>
          )}
        </section>
      ))}
      {a.speeds.length > 0 && (
        <section className="card flat stack" aria-label="Speeds">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>Speeds</strong>
            <span className={`chip ${a.speed_unit === "m/s" ? "ok" : "warn"}`}>{a.speed_unit === "m/s" ? "metres per second" : "pixels per second, not calibrated"}</span>
          </div>
          {a.calibration_check.detail && a.speed_unit !== "m/s" && <p className="subtle">{a.calibration_check.detail}</p>}
          {a.speed_check && (
            <p className="subtle">Against the generator's true speeds: mean error {fmt.pct(a.speed_check.mean_abs_relative_error)}, worst {fmt.pct(a.speed_check.max_abs_relative_error)}, {a.speed_check.true_within_range} of {a.speed_check.tracks.length} true speeds inside the range.</p>
          )}
          <div className="table-wrap">
            <table>
              <thead><tr><th>Track</th><th>Class</th><th className="n">Median</th><th className="n">Range</th></tr></thead>
              <tbody>
                {a.speeds.slice(0, 60).map((s) => (
                  <tr key={s.track}>
                    <td>#{s.track}</td><td>{s.class}</td>
                    <td className="n">{s.median.toFixed(2)} {s.unit}</td>
                    <td className="n">{s.low.toFixed(2)} to {s.high.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <p className="subtle"><span className="num">Analysis {a.analysis_id}</span>{" · "}<a href={`/api/runs/${a.run_id}/analyses/${a.analysis_id}/table.csv`} download>Counts and occupancy as a spreadsheet (CSV)</a></p>
    </>
  );
}
