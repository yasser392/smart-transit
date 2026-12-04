import { useEffect } from "react";
import { api, type Stats, type ValidationRecord } from "../lib/api";
import { formatTime, plural, shortId, VERDICTS } from "../lib/format";
import { usePoll } from "../lib/usePoll";

const WINDOW_MIN = 60;

function Summary({ stats }: { stats: Stats }) {
  const t = stats.today_by_result;
  const through = t.ACCEPTED ?? 0;
  const reused = t.ALREADY_USED ?? 0;
  const forged = t.INVALID_QR ?? 0;
  const other = (t.EXPIRED ?? 0) + (t.NOT_YET_VALID ?? 0) + (t.UNKNOWN_TICKET ?? 0);

  if (stats.today_total === 0) {
    return <p className="summary">No tickets scanned yet today. Book a trip and present it at a gate to see it here.</p>;
  }
  return (
    <p className="summary">
      Today the gates read <b>{plural(stats.today_total, "ticket")}</b>.{" "}
      <b className="go">{through}</b> let a passenger through,{" "}
      <b className="hold">{reused}</b> {reused === 1 ? "was" : "were"} refused as already used
      {forged > 0 && <>, <b className="stop">{forged}</b> {forged === 1 ? "was" : "were"} not genuine</>}
      {other > 0 && <>, and <b className="stop">{other}</b> had the wrong date or no booking</>}.
      <span className="since"> {plural(stats.total, "scan")} recorded since the system went live.</span>
    </p>
  );
}

function Timeline({ rows }: { rows: ValidationRecord[] }) {
  const now = Date.now();
  const start = now - WINDOW_MIN * 60_000;
  const recent = rows.filter((r) => new Date(r.validated_at).getTime() >= start);
  return (
    <figure className="timeline">
      <div className="track" role="img" aria-label={`${plural(recent.length, "scan")} in the last ${WINDOW_MIN} minutes`}>
        {recent.map((r) => {
          const x = ((new Date(r.validated_at).getTime() - start) / (now - start)) * 100;
          return (
            <span
              key={r.id}
              className={`tick ${VERDICTS[r.result]?.signal ?? "stop"}`}
              style={{ left: `${x}%` }}
              title={`${formatTime(r.validated_at)} ${r.gate_id}: ${VERDICTS[r.result]?.headline ?? r.result}`}
            />
          );
        })}
      </div>
      <figcaption>
        <span>{WINDOW_MIN} min ago</span>
        <span>now</span>
      </figcaption>
    </figure>
  );
}

export function GateActivity({ version }: { version: number }) {
  // `version` bumps after each local scan so the feed refreshes immediately.
  const stats = usePoll(api.stats, 5000);
  const log = usePoll(() => api.validations(60), 5000);
  const refreshStats = stats.refresh;
  const refreshLog = log.refresh;
  useEffect(() => {
    if (version > 0) {
      refreshStats();
      refreshLog();
    }
  }, [version, refreshStats, refreshLog]);

  return (
    <section className="activity" aria-labelledby="activity-title">
      <div className="activity-head">
        <h2 id="activity-title">At the gates</h2>
        {(stats.failed || log.failed) && <p className="hint warn">Live feed paused, retrying.</p>}
      </div>

      {stats.data && <Summary stats={stats.data} />}
      {log.data && <Timeline rows={log.data} />}

      {log.data && log.data.length > 0 && (
        <ol className="log">
          {log.data.slice(0, 8).map((r) => {
            const v = VERDICTS[r.result] ?? VERDICTS.ERROR;
            return (
              <li key={r.id} className={v.signal}>
                <time dateTime={r.validated_at}>{formatTime(r.validated_at)}</time>
                <span className="gate">{r.gate_id.replace("GATE-", "Gate ")}</span>
                <span className="what">{v.headline}</span>
                <span className="print">{shortId(r.ticket_id)}</span>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
