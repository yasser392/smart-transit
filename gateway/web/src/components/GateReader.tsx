import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type Verdict } from "../lib/api";
import { formatDay, formatTime, shortId, VERDICTS, type Signal } from "../lib/format";
import { canDecodeQr, canUseCamera, decodeImageFile, scanVideo } from "../lib/scanner";

const GATES = ["GATE-1", "GATE-2", "GATE-3"];

interface Props {
  /** A token handed over from a ticket stub; `nonce` changes on every hand-over. */
  presented: { token: string; nonce: number } | null;
  onValidated: (verdict: Verdict) => void;
}

export function GateReader({ presented, onValidated }: Props) {
  const [gate, setGate] = useState(GATES[0]);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [fault, setFault] = useState<string | null>(null);
  const [flash, setFlash] = useState(0);
  const [cameraOn, setCameraOn] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!presented) return;
    setCode(presented.token);
    inputRef.current?.focus();
  }, [presented]);

  async function validate(raw: string) {
    const qr = raw.trim();
    if (!qr) return;
    setBusy(true);
    setFault(null);
    try {
      const v = await api.validate(qr, gate);
      setVerdict(v);
      setFlash((n) => n + 1);
      onValidated(v);
    } catch (err) {
      setVerdict(null);
      setFault(err instanceof ApiError ? err.message : "The gate can’t reach the validation service.");
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    validate(code);
  }

  async function fromImage(file: File | undefined) {
    if (!file) return;
    try {
      const value = await decodeImageFile(file);
      if (!value) return setFault("No QR code found in that picture.");
      setCode(value);
      validate(value);
    } catch (err) {
      setFault(err instanceof Error ? err.message : String(err));
    }
  }

  // Camera: scan continuously, validate the first code found, then switch off.
  useEffect(() => {
    if (!cameraOn) return;
    const abort = new AbortController();
    let stream: MediaStream | null = null;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        const video = videoRef.current!;
        video.srcObject = stream;
        await video.play();
        const value = await scanVideo(video, abort.signal);
        if (value) {
          setCode(value);
          setCameraOn(false);
          validate(value);
        }
      } catch {
        setFault("Camera unavailable. Allow camera access or paste the code.");
        setCameraOn(false);
      }
    })();
    return () => {
      abort.abort();
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [cameraOn]);

  const look = verdict ? VERDICTS[verdict.result] : null;
  const signal: Signal | "idle" = fault ? "stop" : look?.signal ?? "idle";

  return (
    <section className="reader" aria-labelledby="reader-title">
      <div className="reader-head">
        <h2 id="reader-title">Gate reader</h2>
        <div className="gates" role="radiogroup" aria-label="Gate">
          {GATES.map((g) => (
            <button key={g} type="button" role="radio" aria-checked={gate === g} onClick={() => setGate(g)}>
              {g.replace("GATE-", "Gate ")}
            </button>
          ))}
        </div>
      </div>

      <div className="signal-wrap">
        <div key={flash} className={`signal ${signal}`} aria-hidden="true">
          <svg viewBox="0 0 100 100">
            {signal === "go" && <path d="M28 50h40M54 34l16 16-16 16" />}
            {signal === "hold" && <path d="M50 28v26M50 68v4" />}
            {signal === "stop" && <path d="M34 34l32 32M66 34 34 66" />}
            {signal === "idle" && <circle cx="50" cy="50" r="6" />}
          </svg>
        </div>
        <div className="readout" role="status" aria-live="polite">
          {fault ? (
            <>
              <p className="headline">Reader fault</p>
              <p>{fault}</p>
            </>
          ) : verdict && look ? (
            <>
              <p className="headline">{look.headline}</p>
              <p>{look.reason}</p>
              {verdict.passenger_name && (
                <p className="who">
                  {verdict.passenger_name}
                  {verdict.travel_date && `, ${formatDay(verdict.travel_date)}`}
                </p>
              )}
              {verdict.first_used_at && (
                <p className="who">First scanned at {verdict.first_used_gate?.replace("GATE-", "Gate ")} on {formatTime(verdict.first_used_at)}</p>
              )}
              <p className="ref">Ticket {shortId(verdict.ticket_id)}</p>
            </>
          ) : (
            <>
              <p className="headline">Ready</p>
              <p>Scan a ticket or paste the text of its QR code.</p>
            </>
          )}
        </div>
      </div>

      {cameraOn && <video ref={videoRef} className="camera" muted playsInline aria-label="Camera preview" />}

      <form onSubmit={submit} className="reader-form">
        <label htmlFor="qr-code">QR code text</label>
        <textarea
          id="qr-code"
          ref={inputRef}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          rows={2}
          maxLength={512}
          spellCheck={false}
          placeholder="TT1.…"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              validate(code);
            }
          }}
        />
        <div className="reader-actions">
          <button type="submit" className="scan" disabled={busy || !code.trim()}>
            {busy ? "Checking…" : `Validate at ${gate.replace("GATE-", "Gate ")}`}
          </button>
          {canUseCamera && (
            <button type="button" className="ghost" onClick={() => setCameraOn((on) => !on)}>
              {cameraOn ? "Stop camera" : "Use camera"}
            </button>
          )}
          {canDecodeQr && (
            <label className="ghost file">
              Read a QR picture
              <input type="file" accept="image/*" onChange={(e) => { fromImage(e.target.files?.[0]); e.target.value = ""; }} />
            </label>
          )}
        </div>
      </form>
    </section>
  );
}
