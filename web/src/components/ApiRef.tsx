import { useEffect, useState } from "react";
import { api } from "../api";

type Op = { summary?: string; requestBody?: unknown; parameters?: { name: string; in: string; required?: boolean }[] };
type Spec = { info: { title: string; version: string }; paths: Record<string, Record<string, Op>> };

// The API list is drawn from the server's own OpenAPI description, so it works offline and never drifts.
export function ApiRef() {
  const [spec, setSpec] = useState<Spec | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.get<Spec>("/api/openapi.json").then(setSpec).catch((e) => setErr(e.message));
  }, []);
  const rows = spec ? Object.entries(spec.paths).flatMap(([path, ops]) => Object.entries(ops).map(([method, op]) => ({ path, method: method.toUpperCase(), op }))) : [];
  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="prose">
        <h1>API</h1>
        <p>Everything the interface does goes through this local API on 127.0.0.1. Requests that change anything must send the header <code>X-Parallax: 1</code>, and requests from other websites are refused. The full machine-readable description is at <a href="/api/openapi.json">/api/openapi.json</a>.</p>
      </div>
      {err && <div className="notice bad" role="alert">{err}</div>}
      {!spec && !err && <div className="skeleton" style={{ height: 300 }} aria-busy="true" />}
      {spec && (
        <div className="card table-wrap">
          <table>
            <thead><tr><th>Method</th><th>Path</th><th>What it does</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.method + r.path}>
                  <td className="num">{r.method}</td>
                  <td className="num">{r.path}</td>
                  <td>{r.op.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
