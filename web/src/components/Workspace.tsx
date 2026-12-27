import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fmt, type Analysis, type Evaluation, type Geometry, type RunBrief, type RunRecord, type Tracks, type Video } from "../api";
import { TermsChip } from "./Library";
import { CountsPanel, DrawPanel, RunPanel } from "./panels";
import { ComparePanel, LabelPanel, ScorePanel, type LabelDraft } from "./panels2";
import { ExportPanel, RobotPanel, type RobotView } from "./panels3";
import { Stage, Timeline, type Tool } from "./Stage";

export type Ctx = {
  video: Video;
  runs: RunBrief[];
  run: RunRecord | null;
  tracks: Tracks | null;
  compareTracks: Tracks | null;
  setCompareTracks: (t: Tracks | null) => void;
  selectRun: (id: string | null) => Promise<void>;
  reloadRuns: () => Promise<void>;
  reloadVideo: () => Promise<void>;
  geometry: Geometry;
  setGeometry: (g: Geometry | ((g: Geometry) => Geometry)) => void;
  analysis: Analysis | null;
  setAnalysis: (a: Analysis | null) => void;
  evaluation: Evaluation | null;
  setEvaluation: (e: Evaluation | null) => void;
  frame: number;
  seek: (f: number) => void;
  tool: Tool;
  setTool: (t: Tool) => void;
  labelDraft: LabelDraft | null;
  setLabelDraft: (d: LabelDraft | null | ((d: LabelDraft | null) => LabelDraft | null)) => void;
  robot: RobotView | null;
  setRobot: (r: RobotView | null) => void;
  showTruth: boolean;
  setTab: (t: TabId) => void;
};

const TABS = [
  { id: "run", label: "Run" },
  { id: "draw", label: "Lines and zones" },
  { id: "counts", label: "Counts" },
  { id: "label", label: "Label" },
  { id: "score", label: "Score" },
  { id: "compare", label: "Compare" },
  { id: "export", label: "Export" },
  { id: "robot", label: "Robot" },
] as const;
export type TabId = (typeof TABS)[number]["id"];

export const emptyGeometry = (): Geometry => ({ lines: [], zones: [], calibration: null, anchor: "bottom_center", bucket_s: 60 });

export function Workspace({ videoId }: { videoId: string }) {
  const [video, setVideo] = useState<Video | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunBrief[]>([]);
  const [run, setRun] = useState<RunRecord | null>(null);
  const [tracks, setTracks] = useState<Tracks | null>(null);
  const [compareTracks, setCompareTracks] = useState<Tracks | null>(null);
  const [geometry, setGeometryState] = useState<Geometry>(emptyGeometry);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [frame, setFrame] = useState(0);
  const [tool, setTool] = useState<Tool>({ kind: "none" });
  const [tab, setTab] = useState<TabId>("run");
  const [labelDraft, setLabelDraft] = useState<LabelDraft | null>(null);
  const [robot, setRobot] = useState<RobotView | null>(null);
  const [showTruth, setShowTruth] = useState(false);
  const seekRef = useRef<(f: number) => void>(() => {});

  const geoKey = `parallax-geometry-${videoId}`;
  const setGeometry = useCallback((g: Geometry | ((g: Geometry) => Geometry)) => {
    setGeometryState((prev) => {
      const next = typeof g === "function" ? g(prev) : g;
      localStorage.setItem(geoKey, JSON.stringify(next));
      return next;
    });
  }, [geoKey]);

  const reloadVideo = useCallback(async () => {
    try {
      const v = await api.get<Video & { runs: RunBrief[] }>(`/api/videos/${videoId}`);
      setVideo(v);
      setRuns(v.runs as RunBrief[]);
    } catch (e: any) {
      setError(e.status === 404 ? "This clip is not in the lab. It may have been deleted, or its delete-after date passed." : e.message);
    }
  }, [videoId]);

  const reloadRuns = useCallback(async () => {
    setRuns(await api.get<RunBrief[]>(`/api/runs?video_id=${videoId}`));
  }, [videoId]);

  const selectRun = useCallback(async (id: string | null) => {
    if (!id) {
      setRun(null);
      setTracks(null);
      return;
    }
    const [rec, tr] = await Promise.all([api.get<RunRecord>(`/api/runs/${id}`), api.get<Tracks>(`/api/runs/${id}/tracks`)]);
    setRun(rec);
    setTracks(tr);
    setEvaluation(rec.evaluation);
    setRobot(null);
    if (rec.analyses[0]) setAnalysis(await api.get<Analysis>(`/api/runs/${id}/analyses/${rec.analyses[0].analysis_id}`));
    else setAnalysis(null);
  }, []);

  useEffect(() => {
    setVideo(null);
    setRun(null);
    setTracks(null);
    setAnalysis(null);
    setEvaluation(null);
    setError(null);
    reloadVideo();
  }, [reloadVideo]);

  // geometry: saved draft, else the synthetic scene's own line and zone
  useEffect(() => {
    if (!video) return;
    const saved = localStorage.getItem(geoKey);
    if (saved) {
      try {
        setGeometryState({ ...emptyGeometry(), ...JSON.parse(saved) });
        return;
      } catch {
        /* fall through */
      }
    }
    const s = video.synthetic;
    const g = emptyGeometry();
    if (s) {
      g.anchor = "center";
      g.bucket_s = 5;
      if (s.line) g.lines.push({ id: "L1", name: "Counting line", a: s.line[0], b: s.line[1] });
      if (s.zone) g.zones.push({ id: "Z1", name: "Zone", polygon: s.zone });
    }
    setGeometryState(g);
  }, [video?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const opened = useRef(false);
  useEffect(() => {
    if (!tracks || opened.current || frame !== 0) return;
    opened.current = true;
    let best = tracks.frames[0];
    for (const fr of tracks.frames) if (best && fr.o.length > best.o.length) best = fr;
    if (best && best.f > 0) setTimeout(() => seekRef.current(best.f), 300);
  }, [tracks]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (runs.length && !run) selectRun(runs[0].run_id);
  }, [runs]); // eslint-disable-line react-hooks/exhaustive-deps

  const ctx: Ctx | null = useMemo(() => video && {
    video, runs, run, tracks, compareTracks, setCompareTracks, selectRun, reloadRuns, reloadVideo,
    geometry, setGeometry, analysis, setAnalysis, evaluation, setEvaluation,
    frame, seek: (f: number) => seekRef.current(f), tool, setTool, labelDraft, setLabelDraft, robot, setRobot, showTruth, setTab,
  }, [video, runs, run, tracks, compareTracks, selectRun, reloadRuns, reloadVideo, geometry, setGeometry, analysis, evaluation, frame, tool, labelDraft, robot, showTruth]);

  if (error) return <div className="notice bad" role="alert">{error} <a href="#/">Back to clips</a></div>;
  if (!video || !ctx) {
    return (
      <div className="ws" aria-busy="true">
        <div className="stage skeleton" />
        <div className="card skeleton" style={{ height: 420 }} />
      </div>
    );
  }

  const openTab = (id: TabId) => {
    setTab(id);
    if (id !== "draw" && id !== "label" && id !== "robot") setTool({ kind: "none" });
    if (id !== "robot") setRobot(null);
  };

  const hasTruth = !!video.synthetic || (video.labels?.length ?? 0) > 0;

  return (
    <div>
      <div className="ws-head">
        <a href="#/" className="btn ghost small" aria-label="Back to clips">← Clips</a>
        <h1>{video.name}</h1>
        <TermsChip v={video} />
        {video.synthetic && <span className="chip info">Known truth</span>}
        {video.quality.flags.map((f) => <span key={f.flag} className="chip warn" title={`${f.detail} (${f.how})`}>{f.flag.replace("_", " ")}</span>)}
      </div>
      <div className="ws">
        <div>
          <Stage ctx={ctx} onFrame={setFrame} registerSeek={(fn) => (seekRef.current = fn)} />
          <Timeline ctx={ctx} />
          <div className="row" style={{ marginTop: 8, justifyContent: "space-between" }}>
            <span className="subtle num">
              {video.width}×{video.height} · {video.fps} fps · {video.frame_count} frames · SHA-256 {video.sha256.slice(0, 12)}…
            </span>
            {hasTruth && (
              <label className="check subtle">
                <input type="checkbox" checked={showTruth} onChange={(e) => setShowTruth(e.target.checked)} /> Show labels on the video
              </label>
            )}
          </div>
          {video.synthetic && (
            <p className="subtle" style={{ marginTop: 6 }}>{video.synthetic.description} True line counts: {Object.entries(video.synthetic.line_counts).map(([c, v]) => `${c} ${v.in} in, ${v.out} out`).join("; ") || "none"}.</p>
          )}
        </div>
        <aside className="card panel" aria-label="Lab panel">
          <div className="tabs" role="tablist" aria-label="Steps">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                id={`tab-${t.id}`}
                aria-selected={tab === t.id}
                aria-controls={tab === t.id ? `panel-${t.id}` : undefined}
                tabIndex={tab === t.id ? 0 : -1}
                onClick={() => openTab(t.id)}
                onKeyDown={(e) => {
                  // ARIA tabs: arrows move between tabs, Home and End jump to the ends
                  const i = TABS.findIndex((x) => x.id === t.id);
                  const j = e.key === "ArrowRight" ? (i + 1) % TABS.length : e.key === "ArrowLeft" ? (i - 1 + TABS.length) % TABS.length : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : -1;
                  if (j < 0) return;
                  e.preventDefault();
                  e.stopPropagation();
                  openTab(TABS[j].id);
                  document.getElementById(`tab-${TABS[j].id}`)?.focus();
                }}
              >
                {t.label}
                {t.id === "run" && run && <span className="dot" aria-label="done" />}
                {t.id === "counts" && analysis && <span className="dot" aria-label="done" />}
                {t.id === "score" && evaluation && <span className="dot" aria-label="done" />}
              </button>
            ))}
          </div>
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={tab}
              role="tabpanel"
              id={`panel-${tab}`}
              aria-labelledby={`tab-${tab}`}
              className="panel-body"
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.14, ease: "easeOut" }}
            >
              {tab === "run" && <RunPanel ctx={ctx} />}
              {tab === "draw" && <DrawPanel ctx={ctx} />}
              {tab === "counts" && <CountsPanel ctx={ctx} />}
              {tab === "label" && <LabelPanel ctx={ctx} />}
              {tab === "score" && <ScorePanel ctx={ctx} />}
              {tab === "compare" && <ComparePanel ctx={ctx} />}
              {tab === "export" && <ExportPanel ctx={ctx} />}
              {tab === "robot" && <RobotPanel ctx={ctx} />}
            </motion.div>
          </AnimatePresence>
        </aside>
      </div>
      <p className="subtle" style={{ marginTop: 12 }}>
        Keys: Space play or pause · ← → one frame · Shift + ← → one second · Esc stop drawing. Added {fmt.date(video.ingested_at)}.
      </p>
    </div>
  );
}
