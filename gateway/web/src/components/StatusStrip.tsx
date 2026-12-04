import { api } from "../lib/api";
import { usePoll } from "../lib/usePoll";

export function StatusStrip() {
  const { data } = usePoll(api.versions, 15000);
  const host = window.location.hostname;

  return (
    <header className="strip">
      <a className="brand" href="/" aria-label="Smart Transit home">
        <svg viewBox="0 0 32 32" aria-hidden="true">
          <circle cx="16" cy="16" r="14" />
          <circle cx="16" cy="16" r="6" className="brand-core" />
        </svg>
        Smart Transit
      </a>

      <ul className="services" aria-label="Service status">
        {(data ?? []).map((s) => (
          <li key={s.name} className={s.version ? "up" : "down"}>
            <span className="lamp" aria-hidden="true" />
            {s.name}
            <span className="ver">{s.version ? `v${s.version}` : "not responding"}</span>
          </li>
        ))}
      </ul>

      <nav className="tools" aria-label="Operations tools">
        <a href={`http://${host}:3000`} target="_blank" rel="noreferrer">Grafana</a>
        <a href={`http://${host}:9090`} target="_blank" rel="noreferrer">Prometheus</a>
        <a href={`http://${host}:8088`} target="_blank" rel="noreferrer">Jenkins</a>
        <a href="/api/booking/docs" target="_blank" rel="noreferrer">Booking API</a>
        <a href="/api/validation/docs" target="_blank" rel="noreferrer">Gate API</a>
      </nav>
    </header>
  );
}
