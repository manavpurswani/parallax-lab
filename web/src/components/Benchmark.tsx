import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import { api, fmt } from "../api";
import { useToast } from "../App";
import { CountAccuracy } from "./CountAccuracy";
import { JobProgress, useJob } from "./panels";

type Row = { tracker: string; tracker_name: string; sequence: string; conditions: string; frames: number; HOTA: number; MOTA: number; IDF1: number; IDSW: number; tracker_fps: number | null };
type Summary = { tracker_name: string; HOTA: number; MOTA: number; IDF1: number; AssA: number; DetA: number; IDSW: number; tracker_fps: number; note: string | null };
type Result = { created_at: string; detector: string; dataset: string; rows: Row[]; summary: Record<string, Summary>; averaging: string; caveat: string; hardware: { chip: string } };
type Status = { downloaded: boolean; sequences: string[]; license: { dataset: string; license: string; url: string; checked: string; notes: string; citation: string }; results: Result | null };

const METRIC_HELP: Record<string, string> = {
  HOTA: "Detection and association together",
  IDF1: "How well identities are kept",
  MOTA: "Misses, false boxes and switches",
};

export function Benchmark() {
  const toast = useToast();
  const [st, setSt] = useState<Status | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [accept, setAccept] = useState(false);
  const [detector, setDetector] = useState("FRCNN");
  const [metric, setMetric] = useState<"HOTA" | "IDF1" | "MOTA">("HOTA");
  const dl = useJob();
  const run = useJob();

  const load = () => api.get<Status>("/api/benchmark/mot17").then(setSt).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);

  const download = async () => {
    setErr(null);
    try {
      const j = await dl.start("/api/benchmark/mot17/download", { accept_license: true });
      if (j.status === "error") setErr(j.error);
      await load();
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const go = async () => {
    setErr(null);
    const j = await run.start("/api/benchmark/mot17/run", { detector });
    if (j.status === "error") setErr(j.error);
    else toast("Benchmark finished.");
    await load();
  };

  if (!st) return err ? <div className="notice bad" role="alert">{err}</div> : <div className="skeleton" style={{ height: 300 }} aria-busy="true" />;
  const res = st.results;
  const sorted = res ? Object.entries(res.summary).sort((a, b) => b[1][metric] - a[1][metric]) : [];
  const max = sorted.length ? Math.max(...sorted.map(([, s]) => s[metric])) : 1;

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="prose">
        <h1>Tracker benchmark</h1>
        <p>Compare the trackers on MOT17, a public dataset of street scenes with hand-made labels. Every tracker gets exactly the same detections, so the scores compare how well each one keeps identities, not which detector is better.</p>
      </div>

      <section className="card stack" aria-labelledby="lic-h">
        <h2 id="lic-h">Data and license</h2>
        <p>{st.license.dataset}, licensed <a href="https://creativecommons.org/licenses/by-nc-sa/3.0/" target="_blank" rel="noreferrer">{st.license.license}</a> (checked {fmt.day(st.license.checked)}). {st.license.notes}</p>
        <p className="subtle">Cite: {st.license.citation}.</p>
        {st.downloaded ? (
          <span className="chip ok">Downloaded: {st.sequences.length} validation sequences (labels and public detections, no video frames)</span>
        ) : dl.job ? (
          <JobProgress job={dl.job} />
        ) : (
          <>
            <label className="check">
              <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} /> I will use MOT17 only for non-commercial evaluation, under its license
            </label>
            <div><button className="btn primary" onClick={download} disabled={!accept}>Download about 2 MB</button></div>
          </>
        )}
      </section>

      {st.downloaded && (
        <section className="card stack" aria-labelledby="run-h">
          <h2 id="run-h">Run it</h2>
          <div className="row">
            <label className="row" style={{ gap: 6 }}>
              Detections
              <select value={detector} onChange={(e) => setDetector(e.target.value)} style={{ width: "auto" }}>
                <option value="FRCNN">Faster R-CNN (MOT17 public)</option>
                <option value="SDP">SDP (MOT17 public)</option>
                <option value="DPM">DPM (MOT17 public, weakest)</option>
              </select>
            </label>
            {run.job ? null : <button className="btn primary" onClick={go}>Run all trackers</button>}
          </div>
          {run.job && <JobProgress job={run.job} />}
        </section>
      )}

      {err && <div className="notice bad" role="alert">{err}</div>}

      {res && (
        <section className="card stack" aria-labelledby="res-h">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h2 id="res-h">Results</h2>
            <div className="row" role="group" aria-label="Metric">
              {(["HOTA", "IDF1", "MOTA"] as const).map((m) => (
                <button key={m} className="btn small" aria-pressed={metric === m} onClick={() => setMetric(m)} title={METRIC_HELP[m]}>{m}</button>
              ))}
            </div>
          </div>
          <p className="subtle">{res.dataset}, {res.detector} detections, {fmt.date(res.created_at)} on {res.hardware.chip}. {res.averaging}.</p>
          <div className="bar-chart" role="img" aria-label={`${metric} by tracker: ${sorted.map(([, s]) => `${s.tracker_name} ${fmt.pct(s[metric])}`).join(", ")}`}>
            {sorted.map(([k, s]) => (
              <div key={k} className="bar-row">
                <span>{s.tracker_name}</span>
                <span className="bar-track">
                  <motion.span className="bar-fill" initial={false} animate={{ scaleX: s[metric] / max }} transition={{ duration: 0.25, ease: "easeOut" }} />
                </span>
                <span className="num">{fmt.pct(s[metric])}</span>
              </div>
            ))}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Tracker</th><th className="n">HOTA</th><th className="n">IDF1</th><th className="n">MOTA</th><th className="n">AssA</th><th className="n">ID switches</th><th className="n">Frames/s</th></tr>
              </thead>
              <tbody>
                {sorted.map(([k, s]) => (
                  <tr key={k}>
                    <td>{s.tracker_name}{s.note && <div className="subtle">{s.note}</div>}</td>
                    <td className="n">{fmt.pct(s.HOTA)}</td><td className="n">{fmt.pct(s.IDF1)}</td><td className="n">{fmt.pct(s.MOTA)}</td>
                    <td className="n">{fmt.pct(s.AssA)}</td><td className="n">{s.IDSW}</td><td className="n">{s.tracker_fps}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details>
            <summary>Per sequence</summary>
            <div className="table-wrap" style={{ marginTop: 8 }}>
              <table>
                <thead><tr><th>Sequence</th><th>Conditions</th><th>Tracker</th><th className="n">HOTA</th><th className="n">IDF1</th><th className="n">ID switches</th></tr></thead>
                <tbody>
                  {res.rows.map((r) => (
                    <tr key={r.tracker + r.sequence}>
                      <td className="num">{r.sequence}</td><td>{r.conditions}</td><td>{r.tracker_name}</td>
                      <td className="n">{fmt.pct(r.HOTA)}</td><td className="n">{fmt.pct(r.IDF1)}</td><td className="n">{r.IDSW}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          <div className="notice warn"><div>{res.caveat}</div></div>
        </section>
      )}

      <CountAccuracy />
    </div>
  );
}
