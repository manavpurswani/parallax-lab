import { useEffect, useState } from "react";
import { api, fmt } from "../api";

type Ex = { export_id: string; exported_at: string; run_id: string; series: number; camera: string | null };

export function Exports() {
  const [list, setList] = useState<Ex[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.get<Ex[]>("/api/exports").then(setList).catch((e) => setErr(e.message));
  }, []);

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="prose">
        <h1>Exports</h1>
        <p>Counts and speeds written for the research engine's evidence store. Each file names the clip's hash, the model and weights, the tracker and its settings, the calibration and the measured error, so anyone can check where a number came from.</p>
        <p className="subtle">
          Format <code>parallax.evidence-export</code> version 1, described in <code>docs/EXPORT-FORMAT.md</code>. Check a file with <code>uv run parallax validate-export FILE</code>. Exports are refused for clips with unknown terms and for numbers whose error was never measured.
        </p>
      </div>
      {err && <div className="notice bad" role="alert">{err}</div>}
      {!list && !err && <div className="skeleton" style={{ height: 160 }} aria-busy="true" />}
      {list && list.length === 0 && (
        <div className="notice info">No exports yet. Open a clip, run it, measure counts, then export from the Export tab.</div>
      )}
      {list && list.length > 0 && (
        <div className="card table-wrap">
          <table>
            <thead><tr><th>Export</th><th>Made</th><th>Run</th><th className="n">Series</th><th></th></tr></thead>
            <tbody>
              {list.map((e) => (
                <tr key={e.export_id}>
                  <td className="num">{e.export_id}</td>
                  <td>{fmt.date(e.exported_at)}</td>
                  <td className="num">{e.run_id}</td>
                  <td className="n">{e.series}</td>
                  <td>
                    <a href={`/api/exports/${e.export_id}.json`} download>Download</a>
                    {" · "}
                    <a href={`/api/exports/${e.export_id}.json?redact_hardware=true`} download title="Chip, memory and OS build replaced with 'redacted'">For sharing</a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
