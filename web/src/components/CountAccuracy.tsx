import { useEffect, useState } from "react";
import { api, fmt } from "../api";

type Group = {
  lines: number; true_total: number; predicted_total: number; relative_error: number | null;
  mean_abs_relative_error_per_line: number | null; within_10_percent: number | null; app_range_covers_truth: number | null;
  lines_with_no_truth: number; predicted_on_lines_with_no_truth: number; line_error_p05: number | null; line_error_p95: number | null;
  interval_95: { relative_error: [number, number] | null; sequences: number; method: string; rough?: boolean };
};
type Result = {
  dataset: string; created_at: string; tracker: string; threshold: number;
  model: { model_id: string; name: string };
  license: { dataset: string; license: string; url: string; checked: string };
  results: Record<string, { summary: Record<string, Group> }>;
  caveat: string;
};
type Status = { licenses: Record<string, { dataset: string; license: string; url: string; checked: string }>; downloaded: Record<string, string[]>; results: Result[] };

const RULE_LABEL: Record<string, string> = { once_per_track: "Once per line (default)", every_crossing: "Every change of side" };
const TRACKER_LABEL: Record<string, string> = { bytetrack: "ByteTrack", sort: "SORT", ocsort: "OC-SORT", botsort: "BoT-SORT" };

export function CountAccuracy() {
  const [st, setSt] = useState<Status | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [rule, setRule] = useState("once_per_track");
  const [group, setGroup] = useState("all");

  useEffect(() => {
    api.get<Status>("/api/countcheck").then(setSt).catch((e) => setErr(e.message));
  }, []);

  if (err) return <div className="notice bad" role="alert">{err}</div>;
  if (!st) return <div className="skeleton" style={{ height: 200 }} aria-busy="true" />;
  const groups = Array.from(new Set(st.results.flatMap((r) => Object.keys(r.results[rule]?.summary ?? {}))));
  const rows = st.results
    .filter((r) => r.results[rule]?.summary[group])
    .sort((a, b) => a.dataset.localeCompare(b.dataset) || a.model.name.localeCompare(b.model.name));

  return (
    <section className="card stack" aria-labelledby="cc-h">
      <h2 id="cc-h">Count accuracy on public footage</h2>
      <p>
        How far line counts land from hand-made truth. Seven counting lines are placed by rule on every clip, the same counting code runs on the
        model's tracks and on the labelled tracks, and the intervals resample whole clips, so a handful of clips gives a wide interval.
        This is public street and traffic footage, not yours: it is shown beside unvalidated counts as a reference and never validates them.
      </p>
      {st.results.length === 0 ? (
        <div className="notice info">
          <div>
            No results yet. Run <code>uv run parallax countcheck mot17 --accept-license</code> for people. For vehicles, UA-DETRAC needs a manual download; see <code>docs/COUNT-ACCURACY.md</code>.
          </div>
        </div>
      ) : (
        <>
          <div className="row">
            <label className="row" style={{ gap: 6 }}>
              Counting rule
              <select value={rule} onChange={(e) => setRule(e.target.value)} style={{ width: "auto" }}>
                {Object.entries(RULE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <label className="row" style={{ gap: 6 }}>
              Clips
              <select value={group} onChange={(e) => setGroup(e.target.value)} style={{ width: "auto" }}>
                {groups.map((g) => <option key={g} value={g}>{g}</option>)}
              </select>
            </label>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Data</th><th>Model and tracker</th><th className="n">True</th><th className="n">Counted</th>
                  <th className="n">Error</th><th className="n">95% interval</th><th className="n" title="Mean absolute error of a single line's count, and the range 9 in 10 lines fell in (lines with at least 5 true crossings)">Per line</th>
                  <th className="n" title="How often the app's quick range for unvalidated counts held the true count">Quick range held truth</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const s = r.results[rule].summary[group];
                  const iv = s.interval_95.relative_error;
                  return (
                    <tr key={`${r.dataset}-${r.model.model_id}-${r.tracker}-${r.threshold}`}>
                      <td>{r.license.dataset.split(",")[0]}<div className="subtle">{s.interval_95.sequences} clips, {s.lines} lines{s.lines_with_no_truth > 0 ? `; ${s.predicted_on_lines_with_no_truth} counted on ${s.lines_with_no_truth} lines nobody crossed` : ""}</div></td>
                      <td>{r.model.name}, {TRACKER_LABEL[r.tracker] ?? r.tracker}</td>
                      <td className="n">{s.true_total}</td>
                      <td className="n">{s.predicted_total}</td>
                      <td className="n">{fmt.signedPct(s.relative_error)}</td>
                      <td className="n" style={{ whiteSpace: "nowrap" }}>
                        {iv ? `${fmt.signedPct(iv[0])} to ${fmt.signedPct(iv[1])}` : "too few clips"}
                        {iv && s.interval_95.rough && <div className="subtle">rough: under 10 clips</div>}
                      </td>
                      <td className="n">
                        {fmt.pct(s.mean_abs_relative_error_per_line, 0)}
                        {s.line_error_p05 != null && s.line_error_p95 != null && <div className="subtle" style={{ whiteSpace: "nowrap" }}>9 in 10: {fmt.signedPct(s.line_error_p05)} to {fmt.signedPct(s.line_error_p95)}</div>}
                      </td>
                      <td className="n">{fmt.pct(s.app_range_covers_truth, 0)}</td>
                    </tr>
                  );
                })}
                {rows.length === 0 && <tr><td colSpan={8} className="subtle">No result for this group.</td></tr>}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="subtle">
        {Object.values(st.licenses).map((l, i) => (
          <span key={l.dataset}>{i > 0 && " "}{l.dataset}: {l.license}, non-commercial research use only (checked {fmt.day(l.checked)}).</span>
        ))}{" "}
        The data stays on this computer and is never exported.
      </p>
    </section>
  );
}
