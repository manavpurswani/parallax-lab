import { useEffect, useMemo, useRef, useState } from "react";
import { api, trackColor, type Obj } from "../api";
import type { Ctx } from "./Workspace";
import { boxesAt } from "./panels2";

export type Tool =
  | { kind: "none" }
  | { kind: "line" }
  | { kind: "zone"; points: [number, number][] }
  | { kind: "calib"; points: [number, number][] }
  | { kind: "check"; points: [number, number][] }
  | { kind: "label"; selected: number | null }
  | { kind: "robot-start" }
  | { kind: "robot-goal" }
  | { kind: "corridor"; points: [number, number][] };

const FAIL_COLORS: Record<string, string> = {
  missed: "#d9480f",
  false_detection: "#7e6bc4",
  wrong_class: "#d9a400",
  id_switch: "#c2477a",
  fragmentation: "#2e86ab",
  merge: "#5e9e3a",
};
export const FAIL_LABELS: Record<string, string> = {
  missed: "Missed",
  false_detection: "False detection",
  wrong_class: "Wrong class",
  id_switch: "Identity switch",
  fragmentation: "Track broke",
  merge: "Merged",
};
export const failColor = (t: string) => FAIL_COLORS[t] || "#888";

function inField() {
  const el = document.activeElement as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

export function Stage({ ctx, onFrame, registerSeek }: { ctx: Ctx; onFrame: (f: number) => void; registerSeek: (fn: (f: number) => void) => void }) {
  const { video, tracks, geometry, tool, setTool, frame } = ctx;
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState(false);
  const [drag, setDrag] = useState<{ a: [number, number]; b: [number, number] } | null>(null);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const [truth, setTruth] = useState<Record<string, number[][]> | null>(null);
  const fps = video.fps;
  const total = video.frame_count;

  const byFrame = useMemo(() => {
    const m = new Map<number, Obj[]>();
    tracks?.frames.forEach((fr) => m.set(fr.f, fr.o));
    return m;
  }, [tracks]);
  const cmpByFrame = useMemo(() => {
    const m = new Map<number, Obj[]>();
    ctx.compareTracks?.frames.forEach((fr) => m.set(fr.f, fr.o));
    return m;
  }, [ctx.compareTracks]);

  useEffect(() => {
    if (!ctx.showTruth) return;
    api.get<{ frames?: Record<string, number[][]> }>(`/api/videos/${video.id}/labels`).then((d) => setTruth(d.frames || null)).catch(() => setTruth(null));
  }, [ctx.showTruth, video.id, video.labels?.length]);

  // frame sync
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let handle = 0;
    const toFrame = (t: number) => Math.max(0, Math.min(total - 1, Math.floor(t * fps + 1e-3)));
    const hasRVFC = "requestVideoFrameCallback" in HTMLVideoElement.prototype;
    const loop = (_now: number, meta: { mediaTime: number }) => {
      onFrame(toFrame(meta.mediaTime));
      handle = (v as any).requestVideoFrameCallback(loop);
    };
    if (hasRVFC) handle = (v as any).requestVideoFrameCallback(loop);
    const onSeeked = () => onFrame(toFrame(v.currentTime));
    const onTime = () => !hasRVFC && onFrame(toFrame(v.currentTime));
    v.addEventListener("seeked", onSeeked);
    v.addEventListener("timeupdate", onTime);
    return () => {
      if (hasRVFC) (v as any).cancelVideoFrameCallback?.(handle);
      v.removeEventListener("seeked", onSeeked);
      v.removeEventListener("timeupdate", onTime);
    };
  }, [fps, total, onFrame]);

  const seek = (f: number) => {
    const v = videoRef.current;
    if (!v || !Number.isFinite(f)) return;
    const target = Math.max(0, Math.min(total - 1, Math.round(f)));
    v.currentTime = (target + 0.5) / fps;
    onFrame(target);
  };
  useEffect(() => {
    registerSeek(seek); // a block body: returning seek would make React call it as a cleanup
  });

  const toggle = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => {});
    else v.pause();
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (inField() || e.metaKey || e.ctrlKey || e.altKey) return;
      const step = e.shiftKey ? Math.round(fps) : 1;
      if (e.key === " ") {
        e.preventDefault();
        toggle();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        videoRef.current?.pause();
        seek(frame + step);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        videoRef.current?.pause();
        seek(frame - step);
      } else if (e.key === "Escape") {
        setTool({ kind: "none" });
        setDrag(null);
      } else if (e.key === "Enter" && tool.kind === "zone" && tool.points.length >= 3) {
        finishZone(tool.points);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // pointer -> video pixels
  const toVideo = (e: { clientX: number; clientY: number }): [number, number] => {
    const c = canvasRef.current!;
    const r = c.getBoundingClientRect();
    const s = Math.min(r.width / video.width, r.height / video.height);
    const ox = (r.width - video.width * s) / 2;
    const oy = (r.height - video.height * s) / 2;
    const x = (e.clientX - r.left - ox) / s;
    const y = (e.clientY - r.top - oy) / s;
    return [Math.round(Math.max(0, Math.min(video.width, x)) * 10) / 10, Math.round(Math.max(0, Math.min(video.height, y)) * 10) / 10];
  };

  const finishZone = (pts: [number, number][]) => {
    ctx.setGeometry((g) => {
      const n = g.zones.length + 1;
      let id = `Z${n}`;
      while (g.zones.some((z) => z.id === id) || g.lines.some((l) => l.id === id)) id = `Z${Number(id.slice(1)) + 1}`;
      return { ...g, zones: [...g.zones, { id, name: `Zone ${id.slice(1)}`, polygon: pts }] };
    });
    setTool({ kind: "none" });
  };

  const onDown = (e: React.PointerEvent) => {
    const p = toVideo(e);
    if (tool.kind === "line") {
      (e.target as Element).setPointerCapture(e.pointerId);
      setDrag({ a: p, b: p });
    } else if (tool.kind === "label" && ctx.labelDraft) {
      (e.target as Element).setPointerCapture(e.pointerId);
      setDrag({ a: p, b: p });
    } else if (tool.kind === "zone" || tool.kind === "corridor") {
      const pts = tool.points;
      if (pts.length >= 3 && Math.hypot(pts[0][0] - p[0], pts[0][1] - p[1]) < 12) {
        if (tool.kind === "zone") finishZone(pts);
        else {
          window.dispatchEvent(new CustomEvent("parallax-corridor", { detail: pts }));
          setTool({ kind: "none" });
        }
      } else setTool({ ...tool, points: [...pts, p] });
    } else if (tool.kind === "calib") {
      const pts = [...tool.points, p];
      if (pts.length === 4) {
        window.dispatchEvent(new CustomEvent("parallax-calib", { detail: pts }));
        setTool({ kind: "none" });
      } else setTool({ kind: "calib", points: pts });
    } else if (tool.kind === "check") {
      const pts = [...tool.points, p];
      if (pts.length === 2) {
        window.dispatchEvent(new CustomEvent("parallax-check", { detail: pts }));
        setTool({ kind: "none" });
      } else setTool({ kind: "check", points: pts });
    } else if (tool.kind === "robot-start" || tool.kind === "robot-goal") {
      window.dispatchEvent(new CustomEvent("parallax-robot-point", { detail: { which: tool.kind, p } }));
      setTool({ kind: "none" });
    } else if (tool.kind === "none") {
      toggle();
    }
  };
  const onMove = (e: React.PointerEvent) => {
    const p = toVideo(e);
    setHover(p);
    if (drag) setDrag({ ...drag, b: p });
  };
  const onUp = () => {
    if (!drag) return;
    const len = Math.hypot(drag.b[0] - drag.a[0], drag.b[1] - drag.a[1]);
    if (tool.kind === "line" && len > 8) {
      ctx.setGeometry((g) => {
        let n = g.lines.length + 1;
        while (g.lines.some((l) => l.id === `L${n}`)) n++;
        return { ...g, lines: [...g.lines, { id: `L${n}`, name: `Line ${n}`, a: drag.a, b: drag.b }] };
      });
      setTool({ kind: "none" });
    } else if (tool.kind === "label" && len > 4) {
      const box = [Math.min(drag.a[0], drag.b[0]), Math.min(drag.a[1], drag.b[1]), Math.max(drag.a[0], drag.b[0]), Math.max(drag.a[1], drag.b[1])];
      window.dispatchEvent(new CustomEvent("parallax-label-box", { detail: { box, frame } }));
    } else if (tool.kind === "label") {
      window.dispatchEvent(new CustomEvent("parallax-label-click", { detail: { p: drag.a, frame } }));
    }
    setDrag(null);
  };

  // drawing
  useEffect(() => {
    const c = canvasRef.current;
    const wrap = wrapRef.current;
    if (!c || !wrap) return;
    const dpr = window.devicePixelRatio || 1;
    const r = wrap.getBoundingClientRect();
    c.width = Math.round(r.width * dpr);
    c.height = Math.round(r.height * dpr);
    const g = c.getContext("2d")!;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, c.width, c.height);
    const s = Math.min(r.width / video.width, r.height / video.height) * dpr;
    const ox = (c.width - video.width * s) / 2;
    const oy = (c.height - video.height * s) / 2;
    g.setTransform(s, 0, 0, s, ox, oy);
    const px = 1 / s * dpr; // one CSS pixel in video units
    const font = (size: number) => `500 ${size * px}px "IBM Plex Mono", monospace`;

    // zones
    geometry.zones.forEach((z) => {
      g.beginPath();
      z.polygon.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      g.closePath();
      g.fillStyle = "rgba(23, 162, 160, 0.12)";
      g.fill();
      g.strokeStyle = "rgba(160, 240, 236, 0.9)";
      g.lineWidth = 2 * px;
      g.stroke();
      g.fillStyle = "#e9fffd";
      g.font = font(12);
      g.fillText(z.name || z.id, z.polygon[0][0] + 4 * px, z.polygon[0][1] + 14 * px);
    });
    // lines with direction
    geometry.lines.forEach((l) => drawLine(g, l.a, l.b, l.name || l.id, px, font));

    // calibration
    const cal = geometry.calibration;
    const grid = (geometry as any)._grid as number[][][] | undefined;
    if (grid && ctx.tool.kind !== "calib") {
      g.strokeStyle = "rgba(255, 214, 102, 0.45)";
      g.lineWidth = 1 * px;
      grid.forEach(([a, b]) => {
        g.beginPath();
        g.moveTo(a[0], a[1]);
        g.lineTo(b[0], b[1]);
        g.stroke();
      });
    }
    const calPts = tool.kind === "calib" ? tool.points : cal?.image_px || [];
    calPts.forEach(([x, y], i) => dot(g, x, y, `${i + 1}`, "#ffd666", px, font));
    const chk = tool.kind === "check" ? tool.points : cal?.check ? [cal.check.a_px, cal.check.b_px] : [];
    if (chk.length) {
      chk.forEach(([x, y], i) => dot(g, x, y, i ? "B" : "A", "#9be7ff", px, font));
      if (chk.length === 2) {
        g.setLineDash([6 * px, 4 * px]);
        g.strokeStyle = "#9be7ff";
        g.beginPath();
        g.moveTo(chk[0][0], chk[0][1]);
        g.lineTo(chk[1][0], chk[1][1]);
        g.stroke();
        g.setLineDash([]);
      }
    }

    // trails + boxes
    const objs = byFrame.get(frame) || [];
    if (tracks) {
      const trail = new Map<number, [number, number][]>();
      for (let f = Math.max(0, frame - 30); f <= frame; f++) {
        (byFrame.get(f) || []).forEach((o) => {
          const arr = trail.get(o[6]) || [];
          arr.push([(o[0] + o[2]) / 2, geometry.anchor === "center" ? (o[1] + o[3]) / 2 : o[3]]);
          trail.set(o[6], arr);
        });
      }
      trail.forEach((pts, id) => {
        if (!objs.some((o) => o[6] === id) || pts.length < 2) return;
        g.strokeStyle = trackColor(id);
        g.globalAlpha = 0.75;
        g.lineWidth = 2 * px;
        g.beginPath();
        pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
        g.stroke();
        g.globalAlpha = 1;
      });
      objs.forEach((o) => {
        const col = trackColor(o[6]);
        g.strokeStyle = col;
        g.lineWidth = 2 * px;
        g.strokeRect(o[0], o[1], o[2] - o[0], o[3] - o[1]);
        const label = `#${o[6]} ${tracks.class_names[o[5]] ?? o[5]} ${o[4].toFixed(2)}`;
        g.font = font(11);
        const w = g.measureText(label).width + 8 * px;
        const ly = o[1] - 16 * px < 0 ? o[3] : o[1] - 16 * px;
        g.fillStyle = col;
        g.fillRect(o[0], ly, w, 16 * px);
        g.fillStyle = "#fff";
        g.fillText(label, o[0] + 4 * px, ly + 12 * px);
      });
    }
    // comparison run, dashed
    (cmpByFrame.get(frame) || []).forEach((o) => {
      g.setLineDash([5 * px, 4 * px]);
      g.strokeStyle = "#ffffff";
      g.lineWidth = 1.5 * px;
      g.strokeRect(o[0], o[1], o[2] - o[0], o[3] - o[1]);
      g.setLineDash([]);
      g.font = font(10);
      g.fillStyle = "#ffffff";
      g.fillText(`B#${o[6]}`, o[0] + 2 * px, o[3] - 3 * px);
    });
    // labels
    if (ctx.showTruth && truth) {
      (truth[String(frame)] || []).forEach((row) => {
        g.setLineDash([2 * px, 3 * px]);
        g.strokeStyle = "#ffe066";
        g.lineWidth = 1.5 * px;
        g.strokeRect(row[0], row[1], row[2] - row[0], row[3] - row[1]);
        g.setLineDash([]);
        g.font = font(10);
        g.fillStyle = "#ffe066";
        g.fillText(`L${row[5]}`, row[2] - 18 * px, row[1] + 11 * px);
      });
    }
    // label draft
    if (ctx.labelDraft) {
      boxesAt(ctx.labelDraft, frame).forEach(({ id, box, key }) => {
        const sel = tool.kind === "label" && tool.selected === id;
        g.setLineDash(key ? [] : [6 * px, 3 * px]);
        g.strokeStyle = sel ? "#ffffff" : "#ffd666";
        g.lineWidth = (sel ? 3 : 2) * px;
        g.strokeRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
        g.setLineDash([]);
        g.font = font(11);
        g.fillStyle = sel ? "#ffffff" : "#ffd666";
        g.fillText(`${id}${key ? " key" : ""}`, box[0] + 3 * px, box[1] + 13 * px);
      });
    }
    // robot
    if (ctx.robot) {
      const traj = ctx.robot.trajectory;
      const t = frame / fps;
      const shown = traj.filter((p) => p[0] <= t + 1e-6);
      g.strokeStyle = ctx.robot.injected ? "#ff6b6b" : "#7CFFB2";
      g.lineWidth = 2.5 * px;
      g.beginPath();
      shown.forEach((p, i) => (i ? g.lineTo(p[1], p[2]) : g.moveTo(p[1], p[2])));
      g.stroke();
      const last = shown[shown.length - 1] || traj[0];
      if (last) {
        g.fillStyle = ctx.robot.injected ? "#ff6b6b" : "#7CFFB2";
        g.beginPath();
        g.arc(last[1], last[2], 7 * px, 0, Math.PI * 2);
        g.fill();
        g.strokeStyle = "rgba(255,255,255,0.5)";
        g.lineWidth = 1 * px;
        g.beginPath();
        g.arc(last[1], last[2], ctx.robot.radiusPx, 0, Math.PI * 2);
        g.stroke();
      }
      ctx.robot.marks.forEach(([x, y, label]) => dot(g, x, y, label, "#7CFFB2", px, font));
    }

    // in-progress drawing
    if (drag && tool.kind === "line") drawLine(g, drag.a, drag.b, "new line", px, font);
    if (drag && tool.kind === "label") {
      g.strokeStyle = "#ffffff";
      g.setLineDash([4 * px, 3 * px]);
      g.lineWidth = 2 * px;
      g.strokeRect(Math.min(drag.a[0], drag.b[0]), Math.min(drag.a[1], drag.b[1]), Math.abs(drag.b[0] - drag.a[0]), Math.abs(drag.b[1] - drag.a[1]));
      g.setLineDash([]);
    }
    if ((tool.kind === "zone" || tool.kind === "corridor") && tool.points.length) {
      g.strokeStyle = "#a0f0ec";
      g.lineWidth = 2 * px;
      g.beginPath();
      tool.points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      if (hover) g.lineTo(hover[0], hover[1]);
      g.stroke();
      tool.points.forEach(([x, y], i) => dot(g, x, y, i === 0 ? "1" : "", "#a0f0ec", px, font));
    }
  });

  const status: Record<string, string> = {
    line: "Drag across the video to draw a counting line. The arrow shows which way counts as in.",
    zone: "Click to add corners. Click the first corner or press Enter to close the zone.",
    calib: "Click four points on the ground that form a rectangle you know the size of, in order around it.",
    check: "Click two points a known distance apart.",
    label: "Drag a box around the selected object on this frame. Click a box to select it.",
    "robot-start": "Click where the robot starts.",
    "robot-goal": "Click where the robot should go.",
    corridor: "Click the corners of the crossing area. Click the first corner to finish.",
  };

  return (
    <div>
      <div ref={wrapRef} className="stage" style={{ ["--ar" as any]: `${video.width} / ${video.height}`, cursor: tool.kind === "none" ? "pointer" : "crosshair" }}>
        {video.proxy ? (
          <video
            ref={videoRef}
            src={`/api/videos/${video.id}/proxy.mp4`}
            muted
            playsInline
            preload="auto"
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            aria-label={`Video: ${video.name}`}
          />
        ) : (
          <img src={`/api/videos/${video.id}/frame/${frame}.jpg`} alt={`Frame ${frame}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain" }} />
        )}
        <canvas
          ref={canvasRef}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerLeave={() => setHover(null)}
          aria-hidden="true"
        />
        <div className="hud">
          <span className="chip num">frame {frame}</span>
          <span className="chip num">{(frame / fps).toFixed(2)} s</span>
          {tracks && <span className="chip num">{(byFrame.get(frame) || []).length} tracked</span>}
        </div>
      </div>
      <div className="transport">
        <button className="btn icon-btn" onClick={toggle} aria-label={playing ? "Pause" : "Play"}>{playing ? "❚❚" : "▶"}</button>
        <button className="btn icon-btn" onClick={() => (videoRef.current?.pause(), seek(frame - 1))} aria-label="Previous frame">‹</button>
        <button className="btn icon-btn" onClick={() => (videoRef.current?.pause(), seek(frame + 1))} aria-label="Next frame">›</button>
        <label className="row subtle" style={{ gap: 6 }}>
          Frame
          <input
            type="number"
            min={0}
            max={total - 1}
            value={frame}
            onChange={(e) => seek(Number(e.target.value))}
            style={{ width: 90 }}
            aria-label="Go to frame"
          />
        </label>
        <span className="subtle" role="status" aria-live="polite">{status[tool.kind] || ""}</span>
      </div>
    </div>
  );
}

function drawLine(g: CanvasRenderingContext2D, a: number[], b: number[], name: string, px: number, font: (n: number) => string) {
  g.strokeStyle = "#ffffff";
  g.lineWidth = 2.5 * px;
  g.beginPath();
  g.moveTo(a[0], a[1]);
  g.lineTo(b[0], b[1]);
  g.stroke();
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
  const h = 12 * px;
  g.fillStyle = "#ffffff";
  g.beginPath();
  g.moveTo(b[0], b[1]);
  g.lineTo(b[0] - h * Math.cos(ang - 0.45), b[1] - h * Math.sin(ang - 0.45));
  g.lineTo(b[0] - h * Math.cos(ang + 0.45), b[1] - h * Math.sin(ang + 0.45));
  g.closePath();
  g.fill();
  // left of the arrow (screen coordinates, y down) is "in"
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  // unit normal towards the side where the cross product (b - a) x (p - a) >= 0, which geometry.py counts as in
  const nx = -Math.sin(ang);
  const ny = Math.cos(ang);
  g.font = font(11);
  g.fillStyle = "#ffffff";
  g.fillText("in", mx + nx * 18 * px - 6 * px, my + ny * 18 * px + 4 * px);
  g.fillText("out", mx - nx * 18 * px - 9 * px, my - ny * 18 * px + 4 * px);
  g.fillText(name, a[0] + 6 * px, a[1] + 14 * px);
}

function dot(g: CanvasRenderingContext2D, x: number, y: number, label: string, col: string, px: number, font: (n: number) => string) {
  g.fillStyle = col;
  g.beginPath();
  g.arc(x, y, 5 * px, 0, Math.PI * 2);
  g.fill();
  g.strokeStyle = "#000";
  g.lineWidth = 1 * px;
  g.stroke();
  if (label) {
    g.font = font(11);
    g.fillStyle = col;
    g.fillText(label, x + 7 * px, y - 7 * px);
  }
}

export function Timeline({ ctx }: { ctx: Ctx }) {
  const ref = useRef<HTMLDivElement>(null);
  const total = ctx.video.frame_count;
  const pct = (f: number) => `${(f / Math.max(1, total - 1)) * 100}%`;
  const fails = ctx.evaluation?.failures || [];
  const crossings = (ctx.analysis as any)?.events?.filter((e: any) => e.type === "line_cross") || [];
  const seg = ctx.evaluation?.segment || ctx.labelDraft?.segment;
  const at = (clientX: number) => {
    const r = ref.current!.getBoundingClientRect();
    return Math.round(((clientX - r.left) / r.width) * (total - 1));
  };
  const [dragging, setDragging] = useState(false);
  return (
    <div>
      <div
        ref={ref}
        className="timeline"
        role="slider"
        tabIndex={0}
        aria-label="Timeline"
        aria-valuemin={0}
        aria-valuemax={total - 1}
        aria-valuenow={ctx.frame}
        aria-valuetext={`Frame ${ctx.frame} of ${total - 1}`}
        onPointerDown={(e) => {
          (e.target as Element).setPointerCapture(e.pointerId);
          setDragging(true);
          ctx.seek(at(e.clientX));
        }}
        onPointerMove={(e) => dragging && ctx.seek(at(e.clientX))}
        onPointerUp={() => setDragging(false)}
        onKeyDown={(e) => {
          if (e.key === "Home") ctx.seek(0);
          if (e.key === "End") ctx.seek(total - 1);
        }}
      >
        {seg && <div className="seg" style={{ left: pct(seg[0]), width: `calc(${pct(seg[1] - 1)} - ${pct(seg[0])})` }} title="Labelled frames" />}
        {crossings.map((c: any, i: number) => (
          <div key={`c${i}`} className="mark" style={{ left: pct(c.frame), height: 10, background: "var(--ink-3)", top: 18 }} title={`${c.class} crossed ${c.direction}`} />
        ))}
        {fails.map((f) => (
          <div key={f.id} className="mark" style={{ left: pct(f.frame_start), height: 14, background: failColor(f.type) }} title={`${FAIL_LABELS[f.type]}: ${f.cause}`} />
        ))}
        <div className="playhead" style={{ left: pct(ctx.frame) }} />
      </div>
      {(fails.length > 0 || crossings.length > 0) && (
        <div className="legend" aria-hidden="true">
          {crossings.length > 0 && <span><i style={{ background: "var(--ink-3)" }} />line crossing</span>}
          {Object.keys(ctx.evaluation?.failure_counts || {}).map((t) => (
            <span key={t}><i style={{ background: failColor(t) }} />{FAIL_LABELS[t]}</span>
          ))}
        </div>
      )}
    </div>
  );
}
