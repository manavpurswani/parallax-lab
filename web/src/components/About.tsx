import { Fragment, useEffect, useState } from "react";
import { api } from "../api";

type System = { version: string; hardware: { chip: string; memory_gb: number | null; os: string }; mps_available: boolean; libraries: Record<string, string | null>; ffmpeg: boolean; data_dir: string };

export function About() {
  const [sys, setSys] = useState<System | null>(null);
  useEffect(() => {
    api.get<System>("/api/system").then(setSys).catch(() => setSys(null));
  }, []);

  return (
    <div className="prose">
      <h1>What the lab refuses to do</h1>
      <p>parallax-lab measures what moves in a video: how many objects cross a line, how long they stay in a zone, how fast they go, and how often those numbers are wrong. It is built so it cannot be turned into a tool for watching particular people.</p>

      <h2>Refused by design</h2>
      <ul className="refusals">
        <li><strong>No face recognition, plate reading or re-identification.</strong> Model cards that declare those tasks are rejected when the lab loads them, and appearance-matching settings are removed from every tracker.</li>
        <li><strong>Track numbers are anonymous.</strong> They start at 1 in every run and mean nothing outside that clip. Nothing links an object in one clip to an object in another.</li>
        <li><strong>The simulated robot never follows a person.</strong> It can follow a vehicle, an animal or an object. People are only ever obstacles to avoid.</li>
        <li><strong>Exports hold numbers, never pictures.</strong> The validator rejects any export that contains an image.</li>
        <li><strong>Clips whose terms forbid analysis are refused.</strong> Clips with unknown terms can be explored privately but never exported.</li>
        <li><strong>No quiet model swaps.</strong> If the model you picked cannot run, the run stops and says why.</li>
      </ul>

      <h2>What stays on this computer</h2>
      <p>Everything. Clips, labels, runs and exports live in the lab's data folder{sys ? ` (${sys.data_dir})` : ""}. The server only answers this computer (127.0.0.1) and refuses requests from other websites. There are no accounts, analytics or trackers, and nothing is sent anywhere. Models download their weights once, from their publisher, the first time you use them.</p>
      <p>Clips are deleted after their delete-after date (30 days unless you choose otherwise) when the lab starts, unless you mark them as part of a test set. Audio is removed from every clip when it is added.</p>

      <h2>When a number can be trusted</h2>
      <p>Every count, stay and speed carries a range. A result says <em>Validated on this clip</em> when it was checked against labels on the same clip, <em>Validated on other clips</em> when the range comes from error measured elsewhere, and <em>Unvalidated</em> when no one has measured the error yet. Speeds are in pixels per second unless a calibration has passed a check against a known distance.</p>

      <h2>This installation</h2>
      {sys ? (
        <dl className="kv">
          <dt>Version</dt><dd className="num">{sys.version}</dd>
          <dt>Hardware</dt><dd>{sys.hardware.chip}{sys.hardware.memory_gb ? `, ${sys.hardware.memory_gb} GB` : ""}{sys.mps_available ? ", Apple GPU available" : ""}</dd>
          <dt>Video tools</dt><dd>{sys.ffmpeg ? "ffmpeg found" : "ffmpeg missing: install it to add clips"}</dd>
          {Object.entries(sys.libraries).map(([k, v]) => (
            <Fragment key={k}><dt>{k}</dt><dd className="num">{v ?? "not installed"}</dd></Fragment>
          ))}
        </dl>
      ) : (
        <p className="subtle">The lab's server is not answering. Start it with <code>uv run parallax serve</code>.</p>
      )}

      <h2>Licenses</h2>
      <p>The lab's own code is MIT. It is built on Roboflow's supervision (MIT) and trackers (Apache 2.0). RF-DETR Nano, Small, Medium and Large are Apache 2.0. The optional Ultralytics YOLO connector is AGPL-3.0, which has conditions for commercial use and network services, and is marked as such wherever it appears. The MOT17 benchmark data is CC BY-NC-SA 3.0, non-commercial, and is never committed or redistributed.</p>
    </div>
  );
}
