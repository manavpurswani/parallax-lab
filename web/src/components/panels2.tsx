import { useEffect, useMemo, useState } from "react";
import { api, fmt, type Evaluation, type Failure, type Tracks } from "../api";
import { useToast } from "../App";
import { Empty } from "./panels";
import { FAIL_LABELS, failColor } from "./Stage";
import type { Ctx } from "./Workspace";

// ---------- labels ----------

export type LabelKey = { f: number; box: number[]; hidden: boolean };
export type LabelObj = { id: number; cls: string; keyframes: LabelKey[] };
export type LabelDraft = { segment: [number, number]; classes: string[]; tracks: LabelObj[]; note: string };

const lerp = (a: number[], b: number[], t: number) => a.map((v, i) => v + (b[i] - v) * t);

/** Boxes on one frame, interpolated between keyframes exactly as the server does it. */
export function boxesAt(d: LabelDraft, f: number): { id: number; box: number[]; key: boolean }[] {
  const out: { id: number; box: number[]; key: boolean }[] = [];
  for (const t of d.tracks) {
    const kfs = [...t.keyframes].sort((a, b) => a.f - b.f);
    const exact = kfs.find((k) => k.f === f);
    if (exact) {
      if (!exact.hidden) out.push({ id: t.id, box: exact.box, key: true });
      continue;
    }
    let prev: LabelKey | undefined;
    let next: LabelKey | undefined;
    for (const k of kfs) {
      if (k.f < f) prev = k;
      else if (k.f > f && !next) next = k;
    }
    if (prev && next && !prev.hidden && !next.hidden) out.push({ id: t.id, box: lerp(prev.box, next.box, (f - prev.f) / (next.f - prev.f)), key: false });
  }
  return out;
}

const draftKey = (id: string) => `parallax-labels-draft-${id}`;

export function LabelPanel({ ctx }: { ctx: Ctx }) {
  const toast = useToast();
  const { video, labelDraft: d, setLabelDraft, frame, tool, setTool } = ctx;
  const [classesText, setClassesText] = useState("");
  const [len, setLen] = useState(String(Math.round(video.fps * 10)));
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const selected = tool.kind === "label" ? tool.selected : null;

  // restore a draft saved in this browser
  useEffect(() => {
    if (!d) {
      const saved = localStorage.getItem(draftKey(video.id));
      if (saved) {
        try {
          setLabelDraft(JSON.parse(saved));
        } catch {
          /* ignore broken drafts */
        }
      }
    }
    const known = ctx.run ? Object.keys(ctx.run.summary.tracks_by_class) : [];
    setClassesText((known.length ? known : video.synthetic ? ["disc", "block"] : ["car", "person"]).join(", "));
  }, [video.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (d) {
      localStorage.setItem(draftKey(video.id), JSON.stringify(d));
      if (tool.kind !== "label") setTool({ kind: "label", selected: null });
    }
  }, [d]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = (fn: (d: LabelDraft) => LabelDraft) => setLabelDraft((p) => (p ? fn(p) : p));
  const select = (id: number | null) => setTool({ kind: "label", selected: id });
  const nextId = () => (d && d.tracks.length ? Math.max(...d.tracks.map((t) => t.id)) + 1 : 1);

  const setKey = (id: number, f: number, box: number[] | null, hidden = false) =>
    update((p) => ({
      ...p,
      tracks: p.tracks.map((t) =>
        t.id !== id ? t : { ...t, keyframes: [...t.keyframes.filter((k) => k.f !== f), ...(box ? [{ f, box: box.map((v) => Math.round(v * 10) / 10), hidden }] : [])].sort((a, b) => a.f - b.f) },
      ).filter((t) => t.keyframes.length > 0),
    }));

  // drawing on the video
  useEffect(() => {
    const onBox = (e: Event) => {
      const { box, frame: f } = (e as CustomEvent).detail as { box: number[]; frame: number };
      if (!d) return;
      if (f < d.segment[0] || f >= d.segment[1]) return toast("That frame is outside the labelled segment.", "bad");
      if (selected != null && d.tracks.some((t) => t.id === selected)) setKey(selected, f, box);
      else {
        const id = nextId();
        update((p) => ({ ...p, tracks: [...p.tracks, { id, cls: p.classes[0], keyframes: [{ f, box, hidden: false }] }] }));
        select(id);
      }
    };
    const onClick = (e: Event) => {
      const { p, frame: f } = (e as CustomEvent).detail as { p: number[]; frame: number };
      if (!d) return;
      const hit = boxesAt(d, f).find(({ box }) => p[0] >= box[0] && p[0] <= box[2] && p[1] >= box[1] && p[1] <= box[3]);
      select(hit ? hit.id : null);
    };
    window.addEventListener("parallax-label-box", onBox);
    window.addEventListener("parallax-label-click", onClick);
    return () => {
      window.removeEventListener("parallax-label-box", onBox);
      window.removeEventListener("parallax-label-click", onClick);
    };
  });

  const begin = (prefill: boolean) => {
    setErr(null);
    const classes = classesText.split(",").map((s) => s.trim()).filter(Boolean);
    if (!classes.length) return setErr("Name at least one class.");
    const a = frame;
    const b = Math.min(video.frame_count, a + Math.max(1, Number(len) || 1));
    const draft: LabelDraft = { segment: [a, b], classes, tracks: [], note: "" };
    if (prefill && ctx.tracks) draft.tracks = prefillFrom(ctx.tracks, a, b, classes, Math.max(1, Math.round(video.fps / 2)));
    setLabelDraft(draft);
    select(null);
  };

  const discard = () => {
    if (!confirm("Throw away this draft? Saved label versions are kept.")) return;
    localStorage.removeItem(draftKey(video.id));
    setLabelDraft(null);
    setTool({ kind: "none" });
  };

  const save = async () => {
    if (!d) return;
    setSaving(true);
    setErr(null);
    try {
      const res = await api.post<{ label_version: number }>(`/api/videos/${video.id}/labels`, d);
      toast(`Saved as label version ${res.label_version}.`);
      await ctx.reloadVideo();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setSaving(false);
    }
  };

  const versions = video.labels || [];

  if (!d) {
    return (
      <>
        <p>Label a short stretch of the clip by hand. Scores and count errors are measured against these labels.</p>
        <p className="subtle">Draw a box on a few frames per object and the lab fills the frames between. Every object inside the segment must be labelled, or the run gets blamed for false detections.</p>
        <label className="field">
          Classes
          <input value={classesText} onChange={(e) => setClassesText(e.target.value)} />
          <span className="hint">Use the model's class names (for example car, person, bicycle) so detection scores can be matched.</span>
        </label>
        <label className="field">
          Frames to label, starting at frame {frame}
          <input type="number" min={1} value={len} onChange={(e) => setLen(e.target.value)} />
          <span className="hint">{fmt.dur((Number(len) || 0) / video.fps)} of video.</span>
        </label>
        {err && <div className="notice bad" role="alert">{err}</div>}
        <div className="row">
          <button className="btn primary" onClick={() => begin(false)}>Start labelling</button>
          {ctx.tracks && <button className="btn" onClick={() => begin(true)}>Start from the current run's boxes</button>}
        </div>
        {ctx.tracks && <p className="subtle">Starting from a run saves time, but check every box. Copied mistakes you leave in will make that run look better than it is.</p>}
        <Versions versions={versions} />
      </>
    );
  }

  const sel = d.tracks.find((t) => t.id === selected);
  const inSeg = frame >= d.segment[0] && frame < d.segment[1];
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span>Segment <span className="num">{d.segment[0]} to {d.segment[1] - 1}</span></span>
        <div className="row">
          <button className="btn small" onClick={() => ctx.seek(d.segment[0])}>Go to start</button>
          <button className="btn small ghost danger" onClick={discard}>Discard</button>
        </div>
      </div>
      {!inSeg && <div className="notice warn">The current frame is outside the segment.</div>}
      <div className="row">
        <button className="btn" onClick={() => select(null)} aria-pressed={selected == null}>New object</button>
        <span className="subtle">{selected == null ? "Drag a box on the video to add an object." : `Drag a box to set object ${selected} on this frame.`}</span>
      </div>
      {sel && (
        <div className="card flat stack">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>Object {sel.id}</strong>
            <select aria-label="Class" value={sel.cls} onChange={(e) => update((p) => ({ ...p, tracks: p.tracks.map((t) => (t.id === sel.id ? { ...t, cls: e.target.value } : t)) }))} style={{ width: "auto" }}>
              {d.classes.map((c) => <option key={c}>{c}</option>)}
            </select>
          </div>
          <div className="row">
            <button className="btn small" onClick={() => setKey(sel.id, frame, [0, 0, 1, 1], true)} disabled={!inSeg}>Gone from this frame</button>
            <button className="btn small" onClick={() => setKey(sel.id, frame, null)} disabled={!sel.keyframes.some((k) => k.f === frame)}>Remove this keyframe</button>
            <button className="btn small ghost danger" onClick={() => { update((p) => ({ ...p, tracks: p.tracks.filter((t) => t.id !== sel.id) })); select(null); }}>Delete object</button>
          </div>
          <div className="row" style={{ gap: 4 }}>
            {sel.keyframes.map((k) => (
              <button key={k.f} className={`chip ${k.hidden ? "plain" : "info"} as-btn`} onClick={() => ctx.seek(k.f)} title={k.hidden ? "gone from here" : "keyframe"}>
                {k.f}{k.hidden ? " gone" : ""}
              </button>
            ))}
          </div>
        </div>
      )}
      <div>
        <h3 className="section-label">Objects ({d.tracks.length})</h3>
        <ul className="run-list">
          {d.tracks.map((t) => (
            <li key={t.id} className={t.id === selected ? "on" : ""}>
              <button className="run-pick" onClick={() => select(t.id)} aria-pressed={t.id === selected}>
                <span>Object {t.id} · {t.cls}</span>
                <span className="subtle num">{t.keyframes.filter((k) => !k.hidden).length} keyframes, frames {t.keyframes[0].f} to {t.keyframes[t.keyframes.length - 1].f}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <label className="field">Note<input value={d.note} onChange={(e) => update((p) => ({ ...p, note: e.target.value }))} maxLength={500} placeholder="Who labelled, what was hard" /></label>
      {err && <div className="notice bad" role="alert">{err}</div>}
      <button className="btn primary" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save as a new label version"}</button>
      <p className="subtle">Each save makes a new version. Old versions stay, so every score names the labels it used.</p>
      <Versions versions={versions} />
    </>
  );
}

function prefillFrom(tracks: Tracks, a: number, b: number, classes: string[], every: number): LabelObj[] {
  const byId = new Map<number, LabelObj>();
  const last = new Map<number, number>();
  for (const fr of tracks.frames) {
    if (fr.f < a || fr.f >= b) continue;
    for (const o of fr.o) {
      const cls = tracks.class_names[o[5]];
      const use = classes.includes(cls) ? cls : classes[0];
      let t = byId.get(o[6]);
      if (!t) {
        t = { id: byId.size + 1, cls: use, keyframes: [] };
        byId.set(o[6], t);
      }
      const prev = last.get(o[6]);
      if (prev === undefined || fr.f - prev >= every) {
        if (prev !== undefined && fr.f - prev > every * 2) t.keyframes.push({ f: prev + 1, box: [0, 0, 1, 1], hidden: true });
        t.keyframes.push({ f: fr.f, box: o.slice(0, 4).map((v) => Math.round(v * 10) / 10), hidden: false });
        last.set(o[6], fr.f);
      }
    }
  }
  return [...byId.values()];
}

function Versions({ versions }: { versions: NonNullable<Ctx["video"]["labels"]> }) {
  if (!versions.length) return null;
  return (
    <div>
      <h3 className="section-label">Saved label versions</h3>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Version</th><th>Kind</th><th className="n">Frames</th><th className="n">Objects</th></tr></thead>
          <tbody>
            {[...versions].reverse().map((v) => (
              <tr key={v.label_version}>
                <td>v{v.label_version}</td>
                <td>{v.kind === "synthetic-truth" ? "generator truth" : v.kind}</td>
                <td className="n">{v.segment[0]} to {v.segment[1] - 1}</td>
                <td className="n">{v.objects}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------- score ----------

const METRICS: { key: string; label: string; help: string; pct?: boolean }[] = [
  { key: "HOTA", label: "HOTA", help: "Balances finding objects and keeping their identity. Higher is better.", pct: true },
  { key: "MOTA", label: "MOTA", help: "Penalises misses, false boxes and identity switches. Higher is better.", pct: true },
  { key: "IDF1", label: "IDF1", help: "How often each object keeps the same ID. Higher is better.", pct: true },
  { key: "IDSW", label: "ID switches", help: "Times an object's ID changed. Lower is better." },
  { key: "FN", label: "Missed boxes", help: "Labelled boxes with no matching prediction. Lower is better." },
  { key: "FP", label: "False boxes", help: "Predicted boxes with nothing labelled there. Lower is better." },
];

export function ScorePanel({ ctx }: { ctx: Ctx }) {
  const versions = ctx.video.labels || [];
  const [lv, setLv] = useState<number | null>(versions.length ? versions[versions.length - 1].label_version : null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ev = ctx.evaluation;

  if (!ctx.run) return <Empty>Run detection and tracking first (Run tab).</Empty>;
  if (!versions.length) {
    return (
      <>
        <Empty>This clip has no labels yet, so nothing can be scored.</Empty>
        <button className="btn" onClick={() => ctx.setTab("label")}>Label a segment</button>
      </>
    );
  }

  const go = async () => {
    setBusy(true);
    setErr(null);
    try {
      ctx.setEvaluation(await api.post<Evaluation>(`/api/runs/${ctx.run!.run_id}/evaluate`, { label_version: lv }));
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="row">
        <label className="row subtle" style={{ gap: 6 }}>
          Labels
          <select value={lv ?? ""} onChange={(e) => setLv(Number(e.target.value))} style={{ width: "auto" }}>
            {[...versions].reverse().map((v) => <option key={v.label_version} value={v.label_version}>v{v.label_version} ({v.kind === "synthetic-truth" ? "generator truth" : v.kind})</option>)}
          </select>
        </label>
        <button className="btn primary" onClick={go} disabled={busy}>{busy ? "Scoring…" : ev ? "Score again" : "Score this run"}</button>
      </div>
      {err && <div className="notice bad" role="alert">{err}</div>}
      {ev && <EvalView ev={ev} ctx={ctx} />}
    </>
  );
}

function EvalView({ ev, ctx }: { ev: Evaluation; ctx: Ctx }) {
  const [filter, setFilter] = useState<string | null>(null);
  const [limit, setLimit] = useState(24);
  const t = ev.tracking;
  const fails = useMemo(() => ev.failures.filter((f) => !filter || f.type === filter), [ev, filter]);
  return (
    <>
      <p className="subtle">Against label v{ev.label_version}, frames {ev.segment[0]} to {ev.segment[1] - 1} ({ev.frames} frames).{ev.conditions.length ? ` Footage conditions: ${ev.conditions.join(", ")}.` : ""}</p>
      {t.status !== "ok" ? (
        <div className="notice warn">No labelled boxes in that segment, so tracking cannot be scored.</div>
      ) : (
        <div className="metric-grid">
          {METRICS.map((m) => (
            <div key={m.key} className="metric" title={m.help}>
              <div className="label">{m.label}</div>
              <div className="value">{m.pct ? fmt.pct(t[m.key] as number) : t[m.key]}</div>
            </div>
          ))}
        </div>
      )}
      <details>
        <summary>Detection by class and size</summary>
        <div className="table-wrap" style={{ marginTop: 8 }}>
          <table>
            <thead><tr><th>Class</th><th>Size</th><th className="n">Labelled</th><th className="n">Precision</th><th className="n">Recall</th><th className="n">AP50</th></tr></thead>
            <tbody>
              {Object.entries(ev.detection).flatMap(([cls, r]) =>
                "status" in r
                  ? [<tr key={cls}><td>{cls}</td><td colSpan={5} className="subtle">This model does not know the class "{cls}".</td></tr>]
                  : Object.entries(r).filter(([, v]) => v.n_gt > 0 || v.n_pred > 0).map(([size, v]) => (
                      <tr key={cls + size}>
                        <td>{size === "all" ? cls : ""}</td><td>{size}</td><td className="n">{v.n_gt}</td>
                        <td className="n">{fmt.pct(v.precision)}</td><td className="n">{fmt.pct(v.recall)}</td><td className="n">{fmt.pct(v.ap50)}</td>
                      </tr>
                    )),
              )}
            </tbody>
          </table>
        </div>
      </details>
      <div>
        <h3 className="section-label">Where it went wrong ({ev.failures.length})</h3>
        {ev.failures.length === 0 ? (
          <p className="subtle">No failures found in this segment.</p>
        ) : (
          <>
            <div className="row" style={{ gap: 6, marginBottom: 8 }} role="group" aria-label="Filter failures">
              <button className="btn small" aria-pressed={!filter} onClick={() => setFilter(null)}>All</button>
              {Object.entries(ev.failure_counts).map(([k, n]) => (
                <button key={k} className="btn small" aria-pressed={filter === k} onClick={() => setFilter(k)}>
                  <i className="swatch" style={{ background: failColor(k) }} aria-hidden="true" />{FAIL_LABELS[k]} {n}
                </button>
              ))}
            </div>
            <div className="gallery">
              {fails.slice(0, limit).map((f) => <FailCard key={f.id ?? `${f.type}-${f.frame_start}-${f.box.join()}`} f={f} ctx={ctx} />)}
            </div>
            {fails.length > limit && <button className="btn small" onClick={() => setLimit(limit + 48)} style={{ marginTop: 8 }}>Show more ({fails.length - limit} left)</button>}
          </>
        )}
      </div>
    </>
  );
}

function FailCard({ f, ctx }: { f: Failure; ctx: Ctx }) {
  const { width: W, height: H } = ctx.video;
  const [x1, y1, x2, y2] = f.box;
  const who = f.gt_id != null ? `labelled object ${f.gt_id}` : f.pred_id != null ? `track #${f.pred_id}` : "";
  return (
    <button className="fail" onClick={() => ctx.seek(f.frame_start)} aria-label={`${FAIL_LABELS[f.type]} at frame ${f.frame_start}: ${f.cause}. Jump there.`}>
      <div className="img">
        <img src={`/api/videos/${ctx.video.id}/frame/${f.frame_start}.jpg?w=320`} alt="" loading="lazy" />
        <span className="box" style={{ left: `${(x1 / W) * 100}%`, top: `${(y1 / H) * 100}%`, width: `${((x2 - x1) / W) * 100}%`, height: `${((y2 - y1) / H) * 100}%`, borderColor: failColor(f.type) }} />
      </div>
      <div className="meta">
        <strong><i className="swatch" style={{ background: failColor(f.type) }} aria-hidden="true" />{FAIL_LABELS[f.type]}</strong>
        <span>{f.cause}</span>
        <span className="subtle num">frames {f.frame_start}{f.frame_end !== f.frame_start ? ` to ${f.frame_end}` : ""} · {who}</span>
      </div>
    </button>
  );
}

// ---------- compare ----------

type Compare = {
  a: { run_id: string; model: string; tracker: string; threshold: number };
  b: { run_id: string; model: string; tracker: string; threshold: number };
  differences: { what: string; a: unknown; b: unknown }[];
  metrics: Record<string, { a: number; b: number; delta: number }>;
  same_labels: boolean;
  attribution: string | null;
  evaluations: { a: boolean; b: boolean };
  failures: { a: Record<string, number> | null; b: Record<string, number> | null };
};

const LOWER_BETTER = new Set(["IDSW", "FP", "FN"]);

export function ComparePanel({ ctx }: { ctx: Ctx }) {
  const others = ctx.runs.filter((r) => r.run_id !== ctx.run?.run_id);
  const [b, setB] = useState<string>(others[0]?.run_id ?? "");
  const [res, setRes] = useState<Compare | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const showing = !!ctx.compareTracks;

  useEffect(() => {
    if (!ctx.run || !b) return;
    setErr(null);
    api.get<Compare>(`/api/compare?a=${ctx.run.run_id}&b=${b}`).then(setRes).catch((e) => setErr(e.message));
  }, [ctx.run, b]);

  if (!ctx.run) return <Empty>Run detection and tracking first (Run tab).</Empty>;
  if (!others.length) return <Empty>Make a second run with one setting changed (another tracker, threshold or model), then compare the two here.</Empty>;

  const toggleOverlay = async () => {
    if (showing) return ctx.setCompareTracks(null);
    ctx.setCompareTracks(await api.get<Tracks>(`/api/runs/${b}/tracks`));
  };

  const fmtV = (v: unknown) => (v == null ? "n/a" : typeof v === "object" ? JSON.stringify(v) : String(v));
  return (
    <>
      <p className="subtle">A is the run selected on the Run tab: {ctx.run.model.name} + {ctx.run.tracker.name} at {ctx.run.model.threshold}.</p>
      <label className="field">
        Compare with B
        <select value={b} onChange={(e) => { setB(e.target.value); ctx.setCompareTracks(null); }}>
          {others.map((r) => <option key={r.run_id} value={r.run_id}>{r.model_name} + {r.tracker_name} at {r.threshold} ({fmt.date(r.created_at)})</option>)}
        </select>
      </label>
      <button className="btn" onClick={toggleOverlay} aria-pressed={showing}>{showing ? "Hide B on the video" : "Show B on the video (dashed)"}</button>
      {err && <div className="notice bad" role="alert">{err}</div>}
      {res && (
        <>
          {Object.keys(res.metrics).length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Metric</th><th className="n">A</th><th className="n">B</th><th className="n">B minus A</th></tr></thead>
                <tbody>
                  {Object.entries(res.metrics).map(([k, m]) => {
                    const better = LOWER_BETTER.has(k) ? m.delta < 0 : m.delta > 0;
                    const isPct = !LOWER_BETTER.has(k);
                    return (
                      <tr key={k}>
                        <td>{k}</td>
                        <td className="n">{isPct ? fmt.pct(m.a) : m.a}</td>
                        <td className="n">{isPct ? fmt.pct(m.b) : m.b}</td>
                        <td className="n" style={{ color: m.delta === 0 ? undefined : better ? "var(--ok-ink)" : "var(--bad-ink)" }}>
                          {m.delta > 0 ? "+" : ""}{isPct ? fmt.pct(m.delta) : m.delta}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="notice info">Score both runs on the Score tab (same label version) to compare their metrics. {!res.evaluations.a && "A has no score yet. "}{!res.evaluations.b && "B has no score yet."}</div>
          )}
          {Object.keys(res.metrics).length > 0 && !res.same_labels && <div className="notice warn">The two runs were scored against different labels or frames, so the numbers are not comparable.</div>}
          {res.attribution && <div className="notice info">{res.attribution}</div>}
          <div>
            <h3 className="section-label">What differs</h3>
            {res.differences.length === 0 ? (
              <p className="subtle">Nothing: same clip, model, tracker and settings.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Setting</th><th>A</th><th>B</th></tr></thead>
                  <tbody>{res.differences.map((d) => <tr key={d.what}><td className="num">{d.what}</td><td className="num">{fmtV(d.a)}</td><td className="num">{fmtV(d.b)}</td></tr>)}</tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
