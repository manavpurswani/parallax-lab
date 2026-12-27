import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { api, fmt, trackColor, type Obj, type RunBrief, type Tracks, type Video } from "../api";
import { navigate, useToast } from "../App";

type Scene = { id: string; title: string; description: string; frames: number; fps: number };

export function TermsChip({ v }: { v: Video }) {
  const a = v.terms.analysis_allowed;
  const d = v.terms.derived_storage_allowed;
  if (a === "yes" && d === "yes") return <span className="chip ok" title={`Terms checked ${v.terms.terms_checked}`}>Terms allow export</span>;
  if (a === "yes") return <span className="chip info" title="Analysis is allowed; storing derived counts is not confirmed">Analysis only</span>;
  return <span className="chip warn" title="Unknown terms: private local experiments only, never exported">Terms unknown</span>;
}

export function Library() {
  const [videos, setVideos] = useState<Video[] | null>(null);
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const load = () =>
    api.get<Video[]>("/api/videos").then(setVideos).catch((e) => {
      setError(e.message);
      setVideos([]);
    });
  useEffect(() => {
    load();
    api.get<Scene[]>("/api/scenes").then(setScenes).catch(() => {});
  }, []);

  const makeScene = async (id: string) => {
    setBusy(id);
    try {
      const v = await api.post<Video>("/api/scenes", { scene: id });
      toast(`Made "${v.name.replace("Synthetic: ", "")}". Its true answers are stored as labels.`);
      navigate(`/clip/${v.id}`);
    } catch (e: any) {
      toast(e.message, "bad");
    } finally {
      setBusy(null);
    }
  };

  const remove = async (v: Video) => {
    if (!window.confirm(`Delete "${v.name}", its runs and its labels from this computer? This cannot be undone.`)) return;
    await api.del(`/api/videos/${v.id}`);
    toast(`Deleted ${v.name}.`);
    load();
  };

  const synthetic = new Set((videos || []).filter((v) => v.synthetic).map((v) => v.synthetic!.scene));

  return (
    <div>
      <section className="hero" aria-labelledby="hero-title">
        <div>
          <h1 id="hero-title">See what a tracker gets right, and how often it is wrong.</h1>
          <p className="lede">
            Load a clip, pick a detector and a tracker, draw a counting line. Every count comes with an error range measured against labelled frames, or a plain "unvalidated".
          </p>
          <div className="row" style={{ marginTop: 18 }}>
            <button className="btn primary" onClick={() => makeScene("crossing")} disabled={!!busy}>
              {busy === "crossing" ? "Making the scene..." : synthetic.has("crossing") ? "Open the demo scene" : "Try a demo scene"}
            </button>
            <a className="btn" href="#add-clip">Add your own clip</a>
          </div>
          <p className="subtle" style={{ marginTop: 10 }}>The demo is drawn on this computer, so the true answer is known exactly.</p>
        </div>
        <HeroPreview videos={videos} />
      </section>

      {error && <div className="notice bad" role="alert" style={{ marginTop: 16 }}>{error}</div>}

      <div className="section-title">
        <h2>Your clips</h2>
        {videos && videos.length > 0 && <span className="subtle">{videos.length} stored on this computer</span>}
      </div>
      {videos === null ? (
        <div className="clips" aria-busy="true">
          {[0, 1].map((i) => <div key={i} className="card skeleton" style={{ height: 96 }} />)}
        </div>
      ) : videos.length === 0 ? (
        <div className="card muted">No clips yet. Start with a demo scene below, or add a clip you filmed.</div>
      ) : (
        <ul className="clips" style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {videos.map((v, i) => (
            <motion.li key={v.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2, delay: Math.min(i, 6) * 0.03, ease: "easeOut" }}>
              <div className="card clip-row">
                <a href={`#/clip/${v.id}`} aria-label={`Open ${v.name}`}>
                  <img className="thumb" src={`/api/videos/${v.id}/frame/${Math.min(10, v.frame_count - 1)}.jpg?w=264`} alt="" loading="lazy" />
                </a>
                <div style={{ minWidth: 0 }}>
                  <a href={`#/clip/${v.id}`} style={{ color: "inherit", textDecoration: "none", fontWeight: 600 }}>{v.name}</a>
                  <div className="subtle num">
                    {v.width}×{v.height} · {v.fps} fps · {fmt.dur(v.duration_s)} · {plural(Number(v.runs), "run")} · {plural(v.label_versions ?? 0, "label version")}
                  </div>
                  <div className="row" style={{ gap: 6, marginTop: 6 }}>
                    <TermsChip v={v} />
                    {v.synthetic && <span className="chip info">Known truth</span>}
                    {v.test_set ? <span className="chip plain">Test set, kept</span> : <span className="chip plain">Deleted {fmt.day(v.delete_after!)}</span>}
                    {v.quality.flags.map((f) => <span key={f.flag} className="chip warn" title={f.detail}>{f.flag.replace("_", " ")}</span>)}
                  </div>
                </div>
                <div className="actions row">
                  <a className="btn small" href={`#/clip/${v.id}`}>Open</a>
                  <button className="btn small ghost danger" onClick={() => remove(v)} aria-label={`Delete ${v.name}`}>Delete</button>
                </div>
              </div>
            </motion.li>
          ))}
        </ul>
      )}

      <div className="section-title">
        <h2>Demo scenes with known answers</h2>
      </div>
      <div className="scenes">
        {scenes.map((s) => (
          <button key={s.id} className="card scene-card" onClick={() => makeScene(s.id)} disabled={!!busy} aria-describedby={`scene-${s.id}`}>
            <span className="title">{s.title}</span>
            <span id={`scene-${s.id}`} className="subtle">{s.description}</span>
            <span className="subtle num">{(s.frames / s.fps).toFixed(0)} s · {s.fps} fps{synthetic.has(s.id) ? " · already added" : ""}</span>
            {busy === s.id && <span className="subtle">Making it...</span>}
          </button>
        ))}
      </div>

      <AddClip onAdded={(v) => navigate(`/clip/${v.id}`)} />
    </div>
  );
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

const HERO_FRAME = 110;

function HeroPreview({ videos }: { videos: Video[] | null }) {
  const demo = videos?.find((v) => v.synthetic?.scene === "crossing") || videos?.[0];
  const [objs, setObjs] = useState<{ o: Obj[]; names: string[] } | null>(null);
  useEffect(() => {
    if (!demo || !demo.runs) return;
    api.get<RunBrief[]>(`/api/runs?video_id=${demo.id}`)
      .then((rs) => (rs[0] ? api.get<Tracks>(`/api/runs/${rs[0].run_id}/tracks`) : null))
      .then((t) => t && setObjs({ o: t.frames.find((f) => f.f === HERO_FRAME)?.o || [], names: t.class_names }))
      .catch(() => setObjs(null));
  }, [demo?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!demo) {
    return (
      <figure className="stage-demo" style={{ margin: 0 }} aria-label="What a run looks like">
        <SceneSketch />
      </figure>
    );
  }
  const line = demo.synthetic?.line;
  return (
    <figure style={{ margin: 0 }}>
      <a href={`#/clip/${demo.id}`} className="stage-demo" style={{ display: "block" }} aria-label={`Open ${demo.name}`}>
        <img src={`/api/videos/${demo.id}/frame/${HERO_FRAME}.jpg?w=720`} alt="" style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }} />
        <svg viewBox={`0 0 ${demo.width} ${demo.height}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }} aria-hidden="true">
          {line && <line x1={line[0][0]} y1={line[0][1]} x2={line[1][0]} y2={line[1][1]} stroke="#fff" strokeWidth="2" strokeDasharray="7 5" />}
          {objs?.o.map((o) => (
            <g key={o[6]}>
              <rect x={o[0]} y={o[1]} width={o[2] - o[0]} height={o[3] - o[1]} fill="none" stroke={trackColor(o[6])} strokeWidth="2.5" />
              <rect x={o[0]} y={o[1] - 17} width={78} height={17} fill={trackColor(o[6])} />
              <text x={o[0] + 4} y={o[1] - 5} fontSize="11.5" fill="#fff" fontFamily="IBM Plex Mono">#{o[6]} {objs.names[o[5]]} {o[4].toFixed(2)}</text>
            </g>
          ))}
        </svg>
      </a>
      <figcaption className="subtle" style={{ marginTop: 6 }}>
        {objs ? `Frame ${HERO_FRAME} of ${demo.name}, with the boxes and anonymous track numbers from its latest run.` : demo.name}
      </figcaption>
    </figure>
  );
}

function SceneSketch() {
  // A still of what a run shows: boxes with anonymous track numbers crossing a counting line.
  const boxes = [
    { x: 18, y: 22, w: 9, h: 16, c: "#E4572E", id: 1, label: "disc" },
    { x: 61, y: 48, w: 10, h: 18, c: "#17A2A0", id: 2, label: "block" },
    { x: 34, y: 66, w: 9, h: 16, c: "#D9A400", id: 3, label: "disc" },
  ];
  return (
    <svg viewBox="0 0 100 56.25" width="100%" height="100%" role="img" aria-label="Three tracked shapes and a counting line">
      <rect width="100" height="56.25" fill="#5d6260" />
      <line x1="50" y1="2" x2="50" y2="54" stroke="#fff" strokeWidth="0.6" strokeDasharray="2 1.4" />
      {boxes.map((b) => (
        <g key={b.id}>
          <rect x={b.x} y={(b.y * 56.25) / 100} width={b.w} height={(b.h * 56.25) / 100} fill="none" stroke={b.c} strokeWidth="0.6" />
          <rect x={b.x} y={(b.y * 56.25) / 100 - 3.4} width="12" height="3.4" fill={b.c} />
          <text x={b.x + 0.8} y={(b.y * 56.25) / 100 - 0.9} fontSize="2.4" fill="#fff" fontFamily="IBM Plex Mono">#{b.id} {b.label}</text>
        </g>
      ))}
      <rect x="62" y="2.5" width="35" height="9" rx="1.2" fill="rgb(10 12 12 / 0.75)" />
      <text x="64" y="8.3" fontSize="3" fill="#f1f4f2" fontFamily="IBM Plex Mono">in 3 · out 5 · [3, 3]</text>
    </svg>
  );
}

function AddClip({ onAdded }: { onAdded: (v: Video) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [form, setForm] = useState({
    origin: "",
    owner: "",
    terms: "",
    terms_checked: new Date().toISOString().slice(0, 10),
    analysis_allowed: "unknown",
    derived_storage_allowed: "unknown",
    license: "",
    retention_days: 30,
    test_set: false,
  });
  const inputRef = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));
  const forbidden = form.analysis_allowed === "no";

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    if (!file) return setErr("Choose a video file first.");
    if (forbidden) return;
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(form).forEach(([k, v]) => fd.append(k, String(v)));
    fd.append("name", file.name.replace(/\.[^.]+$/, ""));
    // a weak hint for the recording start; the lab only suggests it and a person must confirm it
    if (file.lastModified) fd.append("file_last_modified_ms", String(file.lastModified));
    setBusy(true);
    try {
      const v = await api.post<Video>("/api/videos", fd);
      toast(`Stored ${v.name}. Hash ${v.sha256.slice(0, 12)}, audio removed.`);
      onAdded(v);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section id="add-clip" aria-labelledby="add-title" style={{ scrollMarginTop: 80 }}>
      <div className="section-title">
        <h2 id="add-title">Add a clip</h2>
      </div>
      <form className="card stack" onSubmit={submit} noValidate>
        <div
          className={`dropzone ${over ? "over" : ""}`}
          role="button"
          tabIndex={0}
          aria-label="Choose a video file"
          onClick={() => inputRef.current?.click()}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), inputRef.current?.click())}
          onDragOver={(e) => (e.preventDefault(), setOver(true))}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
          }}
        >
          {file ? (
            <span><strong>{file.name}</strong> <span className="subtle num">({(file.size / 2 ** 20).toFixed(1)} MB)</span></span>
          ) : (
            <span>Drop a video here, or choose one. <span className="subtle">MP4, MOV, MKV, AVI or WebM.</span></span>
          )}
          <input ref={inputRef} type="file" accept="video/*,.mkv" hidden onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </div>
        <p className="subtle">
          The lab records where every clip came from and what its terms allow. Clips whose terms forbid analysis are refused. Unknown terms are fine for private experiments, but those clips can never be exported.
        </p>
        <div className="grid2">
          <label className="field">How was it made, or where is it from?
            <input value={form.origin} onChange={(e) => set("origin", e.target.value)} placeholder="Filmed from my window with my phone" required />
          </label>
          <label className="field">Who owns it?
            <input value={form.owner} onChange={(e) => set("owner", e.target.value)} placeholder="Me" required />
          </label>
        </div>
        <label className="field">Its terms, a summary of them, or a link
          <textarea value={form.terms} onChange={(e) => set("terms", e.target.value)} placeholder="My own footage. CC BY 4.0." required />
        </label>
        <div className="grid2">
          <label className="field">Date you read the terms
            <input type="date" value={form.terms_checked} max={new Date().toISOString().slice(0, 10)} onChange={(e) => set("terms_checked", e.target.value)} />
          </label>
          <label className="field">License name <span className="hint">Optional</span>
            <input value={form.license} onChange={(e) => set("license", e.target.value)} placeholder="CC BY 4.0" />
          </label>
        </div>
        <div className="grid2">
          <fieldset className="radio-group">
            <legend>Do the terms allow analysing it?</legend>
            {["yes", "no", "unknown"].map((o) => (
              <label key={o} className="check"><input type="radio" name="analysis" checked={form.analysis_allowed === o} onChange={() => set("analysis_allowed", o)} /> {o === "unknown" ? "I don't know" : o[0].toUpperCase() + o.slice(1)}</label>
            ))}
          </fieldset>
          <fieldset className="radio-group">
            <legend>Do they allow storing counts made from it?</legend>
            {["yes", "no", "unknown"].map((o) => (
              <label key={o} className="check"><input type="radio" name="derived" checked={form.derived_storage_allowed === o} onChange={() => set("derived_storage_allowed", o)} /> {o === "unknown" ? "I don't know" : o[0].toUpperCase() + o.slice(1)}</label>
            ))}
          </fieldset>
        </div>
        <div className="grid2">
          <label className="field">Delete the clip after <span className="hint">Days. Runs and labels go with it.</span>
            <input type="number" min={1} max={3650} value={form.retention_days} onChange={(e) => set("retention_days", Number(e.target.value))} disabled={form.test_set} />
          </label>
          <label className="check" style={{ alignSelf: "end" }}>
            <input type="checkbox" checked={form.test_set} onChange={(e) => set("test_set", e.target.checked)} /> Keep it as part of a test set
          </label>
        </div>
        {forbidden && <div className="notice bad" role="alert">The terms forbid analysis, so the lab will not store this clip. Use footage you filmed or footage whose license allows analysis.</div>}
        {err && <div className="notice bad" role="alert">{err}</div>}
        <div className="row">
          <button className="btn primary" type="submit" disabled={busy || forbidden || !file}>{busy ? "Storing and hashing..." : "Store the clip"}</button>
          <span className="subtle">Audio is removed. The file stays on this computer.</span>
        </div>
      </form>
    </section>
  );
}
