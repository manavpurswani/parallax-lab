import { useEffect, useMemo, useState } from "react";
import { api, ApiError, type RecordingStart as RS, type StartPreview, type StartSuggestion } from "../api";
import { useToast } from "../App";
import type { Ctx } from "./Workspace";

// The wall-clock time of the clip's first frame. Suggested from file metadata when there is
// some, always shown for checking, never assumed. The server resolves the zone, refuses
// skipped or doubled local times, and records whether the value was typed or confirmed.

const BROWSER_ZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

function zoneList(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (k: string) => string[] };
  const names = intl.supportedValuesOf ? intl.supportedValuesOf("timeZone") : [BROWSER_ZONE];
  return Array.from(new Set(["UTC", BROWSER_ZONE, ...names]));
}

// "2026-05-01T18:03:22Z" shown as a wall-clock reading in `zone`
function localIn(instant: string, zone: string): { date: string; time: string } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(instant));
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "00";
  return { date: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}:${get("second")}` };
}

function prefill(s: StartSuggestion | null): { date: string; time: string; zone: string } {
  if (s?.local && s.offset) {
    const [d, t] = s.local.split("T");
    return { date: d, time: t.slice(0, 8), zone: `UTC${s.offset}` };
  }
  if (s) return { ...localIn(s.instant, BROWSER_ZONE), zone: BROWSER_ZONE };
  return { date: "", time: "", zone: BROWSER_ZONE };
}

function sourceText(src: string, label?: string): string {
  if (src === "typed") return "typed in by you";
  if (src === "file_modified_time") return "confirmed from the file's last-modified time";
  return `confirmed from the file's ${label || src.replace("metadata:", "")}`;
}

export function RecordingStartPanel({ ctx }: { ctx: Ctx }) {
  const toast = useToast();
  const [st, setSt] = useState<RS | null>(null);
  const [editing, setEditing] = useState(false);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [zone, setZone] = useState(BROWSER_ZONE);
  const [fold, setFold] = useState<number | null>(null);
  const [options, setOptions] = useState<{ fold: number; offset: string; utc: string }[] | null>(null);
  const [ambiguity, setAmbiguity] = useState<string>("");
  const [preview, setPreview] = useState<StartPreview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const zones = useMemo(() => {
    const z = zoneList();
    return zone && !z.includes(zone) ? [zone, ...z] : z;
  }, [zone]);
  const vid = ctx.video.id;

  useEffect(() => {
    setSt(null);
    api.get<RS>(`/api/videos/${vid}/recording-start`).then((r) => {
      setSt(r);
      const p = prefill(r.suggestion);
      setDate(p.date); setTime(p.time); setZone(p.zone);
      setEditing(!r.recorded_at);
    }).catch((e) => setErr(e.message));
  }, [vid]);

  // any edit invalidates the last check
  useEffect(() => { setPreview(null); setErr(null); }, [date, time, zone, fold]);
  useEffect(() => { setFold(null); setOptions(null); }, [date, time, zone]);

  if (!st) return <div className="skeleton" style={{ height: 90 }} aria-busy="true" />;

  const body = () => ({ local: `${date}T${time.length === 5 ? `${time}:00` : time}`, time_zone: zone, fold });

  const doCheck = async () => {
    setErr(null);
    if (!date || !time) return setErr("Enter both the date and the time.");
    setBusy(true);
    try {
      const r = await api.post<{ preview: StartPreview }>(`/api/videos/${vid}/recording-start`, { ...body(), confirm: false });
      setPreview(r.preview);
    } catch (e) {
      const ex = e as ApiError;
      const d = ex.body?.detail;
      if (d?.code === "ambiguous") {
        setOptions(d.options);
        setAmbiguity(ex.message);
      } else setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const doSave = async () => {
    setBusy(true);
    try {
      const r = await api.post<RS>(`/api/videos/${vid}/recording-start`, { ...body(), confirm: true });
      setSt(r);
      setEditing(false);
      setPreview(null);
      await ctx.reloadVideo();
      toast("Recording start saved.");
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const doClear = async () => {
    const r = await api.del<RS>(`/api/videos/${vid}/recording-start`);
    setSt(r);
    const p = prefill(r.suggestion);
    setDate(p.date); setTime(p.time); setZone(p.zone);
    setEditing(true);
    await ctx.reloadVideo();
  };

  const sug = st.suggestion;
  return (
    <section className="stack" aria-labelledby="rs-h">
      <h3 id="rs-h" className="section-label">Recording start</h3>
      {!editing && st.recorded_at && st.info ? (
        <>
          <dl className="kv">
            <dt>First frame</dt>
            <dd className="num">{st.info.entered_local.replace("T", " ")} {st.info.time_zone} (UTC{st.info.offset})</dd>
            <dt>In UTC</dt>
            <dd className="num">{new Date(st.recorded_at).toISOString().replace(".000Z", "Z")}</dd>
            <dt>Source</dt>
            <dd>{sourceText(st.info.source, st.info.suggestion?.label)}</dd>
          </dl>
          <div className="row">
            <button className="btn" onClick={() => setEditing(true)}>Change</button>
            <button className="btn link" onClick={doClear}>Remove</button>
          </div>
        </>
      ) : (
        <>
          <p className="subtle">
            When did the first frame happen? Exports use this to put real times on every bucket. The research engine
            refuses real footage without it.
          </p>
          {sug ? (
            <div className="notice info"><div>Filled in from {sug.label} (<span className="num">{sug.raw}</span>). {sug.caution} Check it before you confirm.</div></div>
          ) : (
            <div className="notice info"><div>The file carries no creation time, so type it in. A clock visible in the footage is the best reference.</div></div>
          )}
          <div className="grid2">
            <label className="field">Date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} required /></label>
            <label className="field">Time (with seconds)<input type="time" step={1} value={time} onChange={(e) => setTime(e.target.value)} required /></label>
          </div>
          <label className="field">
            Time zone where it was filmed
            <select value={zone} onChange={(e) => setZone(e.target.value)}>
              {zones.map((z) => <option key={z} value={z}>{z === BROWSER_ZONE ? `${z} (this computer)` : z}</option>)}
            </select>
          </label>
          {options && (
            <fieldset className="radio-group">
              <legend>{ambiguity || "This time happened twice. Which one?"}</legend>
              {options.map((o) => (
                <label key={o.fold} className="row" style={{ gap: 8 }}>
                  <input type="radio" name="fold" checked={fold === o.fold} onChange={() => setFold(o.fold)} />
                  {o.fold === 0 ? "The first time" : "The second time"} <span className="subtle num">UTC{o.offset}</span>
                </label>
              ))}
            </fieldset>
          )}
          {err && <div className="notice bad" role="alert">{err}</div>}
          {preview && (
            <div className="notice ok" role="status">
              <div className="stack" style={{ gap: 6 }}>
                <div>
                  Starts <strong className="num">{preview.entered_local.replace("T", " ")}</strong> ({preview.time_zone}, UTC{preview.offset}),
                  which is <span className="num">{preview.utc}</span>. The clip ends at <span className="num">{preview.ends_utc}</span>.
                </div>
                <div className="subtle">Saved as {sourceText(preview.source, sug?.label)}.</div>
                {preview.warnings.map((w) => <div key={w}>{w}</div>)}
              </div>
            </div>
          )}
          <div className="row">
            {!preview ? (
              <button className="btn" onClick={doCheck} disabled={busy || (options !== null && fold === null)}>Check this time</button>
            ) : (
              <button className="btn primary" onClick={doSave} disabled={busy}>Confirm recording start</button>
            )}
            {st.recorded_at && <button className="btn link" onClick={() => setEditing(false)}>Cancel</button>}
          </div>
        </>
      )}
    </section>
  );
}
