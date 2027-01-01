// Thin client for the local API. Every change carries X-Parallax so other sites cannot drive the lab.

export type Terms = {
  origin: string;
  owner: string;
  terms: string;
  terms_checked: string;
  analysis_allowed: "yes" | "no" | "unknown";
  derived_storage_allowed: "yes" | "no" | "unknown";
  license?: string | null;
};

export type Flag = { flag: string; detail: string; how: string };

export type Synthetic = {
  scene: string;
  title: string;
  description: string;
  line: [number, number][] | null;
  zone: [number, number][] | null;
  calibration: { image_px: [number, number][]; ground_m: [number, number][] };
  line_counts: Record<string, { in: number; out: number }>;
  objects: { id: number; cls: string; speed_mps: number }[];
};

export type Video = {
  id: string;
  name: string;
  sha256: string;
  width: number;
  height: number;
  fps: number;
  frame_count: number;
  duration_s: number;
  ingested_at: string;
  terms: Terms;
  quality: { flags: Flag[]; mean_brightness: number; median_sharpness: number };
  test_set: boolean;
  delete_after: string | null;
  synthetic: Synthetic | null;
  proxy: boolean;
  audio_removed: boolean;
  recorded_at?: string | null;
  recorded_at_info?: RecordingInfo | null;
  recorded_at_suggestion?: StartSuggestion | null;
  label_versions?: number;
  runs?: number | RunBrief[];
  labels?: LabelVersion[];
};

export type StartSuggestion = {
  instant: string;
  local: string | null;
  offset: string | null;
  source: string;
  label: string;
  raw: string;
  caution: string;
};

export type RecordingInfo = {
  source: string;
  time_zone: string;
  offset: string;
  entered_local: string;
  fold: number;
  confirmed_at: string;
  suggestion: StartSuggestion | null;
  differs_from_suggestion_s: number | null;
};

export type StartPreview = {
  recorded_at: string;
  utc: string;
  ends_utc: string;
  time_zone: string;
  offset: string;
  entered_local: string;
  fold: number;
  source: string;
  differs_from_suggestion_s: number | null;
  warnings: string[];
};

export type RecordingStart = { recorded_at: string | null; info: RecordingInfo | null; suggestion: StartSuggestion | null; duration_s?: number };

export type LabelVersion = {
  label_version: number;
  created_at: string;
  kind: string;
  note: string;
  segment: [number, number];
  classes: string[];
  objects: number;
};

export type ModelCard = {
  id: string;
  name: string;
  family: string;
  connector: string;
  license: string;
  license_url: string;
  license_note: string;
  license_flag?: string;
  commercial_use: string;
  classes: string[] | "coco80";
  summary: string;
  weaknesses: string[];
  install: string;
  available: boolean;
  reason: string | null;
  published?: Record<string, number | string>;
  measured?: { source: string; fps_mps?: number; fps_cpu?: number };
};

export type TrackerSetting = { name: string; type: "int" | "float" | "bool" | "str"; default: unknown; choices?: string[] };
export type TrackerInfo = { id: string; name: string; summary: string; library: string; license: string; settings: TrackerSetting[] };

export type RunBrief = {
  run_id: string;
  created_at: string;
  note: string;
  model: string;
  model_name: string;
  tracker: string;
  tracker_name: string;
  threshold: number;
  device: string;
  summary: { tracks: number; tracks_by_class: Record<string, number>; short_tracks: number; class_flips: number; boxes: number };
  timing: { detect_fps: number | null; pipeline_fps: number | null; frames: number; detections_from_cache: boolean };
};

export type Obj = [number, number, number, number, number, number, number]; // x1 y1 x2 y2 score class track
export type Tracks = { class_names: string[]; frames: { f: number; t: number; o: Obj[] }[] };

export type Failure = {
  id: number;
  type: "missed" | "false_detection" | "wrong_class" | "id_switch" | "fragmentation" | "merge";
  cause: string;
  frame_start: number;
  frame_end: number;
  box: number[];
  gt_id?: number;
  pred_id?: number;
  previous_pred_id?: number;
  score?: number;
};

export type Evaluation = {
  run_id: string;
  label_version: number;
  label_kind: string;
  segment: [number, number];
  frames: number;
  tracking: Record<string, number | string>;
  detection: Record<string, Record<string, { n_gt: number; n_pred: number; precision: number | null; recall: number | null; ap50: number | null }> | { status: string }>;
  failures: Failure[];
  failure_counts: Record<string, number>;
  conditions: string[];
};

export type PublicReference = {
  dataset: string; dataset_name: string; license: string; classes: string[]; count: number; threshold: number;
  anchor: string; created_at: string; count_rule: string; sequences: number; lines: number; relative_error: number;
  interval_95: [number, number] | null; interval_rough: boolean; mean_abs_relative_error_per_line: number | null;
  line_error_90: [number, number] | null; quick_range_covered_truth: number; settings_match: boolean; mismatch: string[];
  low: number | null; high: number | null;
};
export type Point = { bucket: number; start_s: number; end_s: number; value: number; low: number; high: number; true?: number };
export type LineResult = {
  line: { id: string; name: string; a: number[]; b: number[] };
  status: "validated" | "validated elsewhere" | "unvalidated";
  total: number;
  low: number;
  high: number;
  true_total: number | null;
  count_error: number | null;
  true_within_range: boolean | null;
  near_line_track_ends: number;
  public_reference?: PublicReference[];
  series: { class: string; direction: "in" | "out"; points: Point[]; total: number; true_total: number | null }[];
};
export type OccPoint = { bucket: number; start_s: number; end_s: number; value: number | null; seconds: number; low?: number; high?: number; true?: number };
export type Occupancy = {
  class: string;
  status: "validated" | "validated elsewhere" | "unvalidated";
  error: { scope: string; mean_error: number; sd_error: number; labelled_frames: number } | null;
  points: OccPoint[];
};
export type Stay = { track: number; class: string; zone: string; dwell_s: number; low_s: number; high_s: number; partial: boolean; partial_reason: string | null; enter_frame: number };
export type Speed = { track: number; class: string; unit: string; median: number; low: number; high: number; steps: number };
export type Analysis = {
  analysis_id: string;
  run_id: string;
  geometry: Geometry;
  calibration_check: { status: string; passed: boolean; detail?: string; relative_error?: number; measured_m?: number; true_m?: number };
  speed_unit: "m/s" | "px/s";
  condition_flags: string[];
  validation: { this_clip: { label_version: number; kind: string } | null; pooled: { checks: number; true_events: number; relative_error_min: number; relative_error_max: number; conditions: string[] } | null };
  lines: LineResult[];
  zones: { zone: { id: string; name: string; polygon: number[][] }; stays: Stay[]; complete_stays: number; partial_stays: number; mean_dwell_s: number | null; status: string; occupancy_by_class?: Occupancy[] }[];
  speeds: Speed[];
  speed_check: { mean_abs_relative_error: number; max_abs_relative_error: number; true_within_range: number; tracks: { track: number; true_mps: number; measured_mps: number; relative_error: number }[] } | null;
};

export type Geometry = {
  lines: { id: string; name: string; a: [number, number]; b: [number, number] }[];
  zones: { id: string; name: string; polygon: [number, number][] }[];
  calibration: { image_px: [number, number][]; ground_m: [number, number][]; check: { a_px: number[]; b_px: number[]; distance_m: number } | null } | null;
  anchor: "bottom_center" | "center";
  bucket_s: number;
  sensitivity_px?: number;
  count_rule?: "once_per_track" | "every_crossing";
};

export type RunRecord = {
  run_id: string;
  created_at: string;
  spec: Record<string, unknown>;
  video: { id: string; name: string; sha256: string; frame_range: [number, number]; fps: number; width: number; height: number };
  model: { model_id: string; name: string; version: string; weights_sha256: string | null; device: string; license: string; license_flag?: string | null; threshold: number; classes: string[] | null };
  tracker: { id: string; name: string; version: string; settings: Record<string, unknown> };
  code: { parallax_lab: string; commit: string | null; uncommitted_changes_in_src: boolean | null };
  libraries: Record<string, string | null>;
  hardware: { chip: string; memory_gb: number | null; os: string };
  timing: { detect_fps: number | null; pipeline_fps: number | null; frames: number; detections_from_cache: boolean; detect_ms: number; track_ms: number };
  summary: RunBrief["summary"];
  analyses: { analysis_id: string; created_at: string; lines: number; zones: number; speed_unit: string }[];
  evaluation: Evaluation | null;
  reproduction: { verdict: string; max_box_deviation_px: number; byte_identical: boolean } | null;
  annotated: boolean;
};

export type Job = { id: string; kind: string; status: "queued" | "running" | "done" | "error" | "cancelled"; progress: number; message: string; result: any; error: string | null };

export class ApiError extends Error {
  status: number;
  body: any;
  constructor(status: number, message: string, body: any) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (method !== "GET") (init.headers as Record<string, string>)["X-Parallax"] = "1";
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError(0, "The lab's server is not answering. Start it with: uv run parallax serve", null);
  }
  const text = await res.text();
  const data = text ? safeJson(text) : null;
  if (!res.ok) {
    const detail = data && typeof data === "object" ? data.detail : null;
    const msg = typeof detail === "string" ? detail
      : Array.isArray(detail) ? detail.map((d: any) => d.msg).join("; ")
      : detail && typeof detail.message === "string" ? detail.message
      : `Request failed (${res.status})`;
    throw new ApiError(res.status, msg, data);
  }
  return data as T;
}

function safeJson(t: string) {
  try {
    return JSON.parse(t);
  } catch {
    return t;
  }
}

export const api = {
  get: <T>(p: string) => request<T>("GET", p),
  post: <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
  patch: <T>(p: string, b?: unknown) => request<T>("PATCH", p, b ?? {}),
  del: <T>(p: string) => request<T>("DELETE", p),
};

export async function waitForJob(id: string, onProgress: (j: Job) => void, signal?: { cancelled: boolean }): Promise<Job> {
  for (;;) {
    const j = await api.get<Job>(`/api/jobs/${id}`);
    onProgress(j);
    if (j.status === "done" || j.status === "error" || j.status === "cancelled") return j;
    if (signal?.cancelled) await api.post(`/api/jobs/${id}/cancel`);
    await new Promise((r) => setTimeout(r, 350));
  }
}

export const fmt = {
  pct: (v: number | null | undefined, d = 1) => (v == null ? "n/a" : `${(v * 100).toFixed(d)}%`),
  signedPct: (v: number | null | undefined, d = 0) => (v == null ? "n/a" : `${v > 0 ? "+" : v < 0 ? "\u2212" : ""}${Math.abs(v * 100).toFixed(d)}%`),
  num: (v: number | null | undefined, d = 2) => (v == null ? "n/a" : v.toFixed(d)),
  date: (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }),
  day: (iso: string) => new Date(iso + (iso.length === 10 ? "T00:00:00" : "")).toLocaleDateString(undefined, { dateStyle: "medium" }),
  dur: (s: number) => (s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`),
};

export const TRACK_COLORS = ["#E4572E", "#17A2A0", "#D9A400", "#5E9E3A", "#7E6BC4", "#2E86AB", "#C2477A", "#8A6D3B"];
export const trackColor = (id: number) => TRACK_COLORS[(id - 1) % TRACK_COLORS.length];
