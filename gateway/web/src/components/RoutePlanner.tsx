import { useState, type FormEvent } from "react";
import { api, ApiError, type Booking } from "../lib/api";
import { CURRENCY, FARE_PER_TICKET, money, STATIONS, todayISO } from "../lib/format";

interface Props {
  onBooked: (booking: Booking) => void;
}

export function RoutePlanner({ onBooked }: Props) {
  const [origin, setOrigin] = useState("Sidi Bel Abbès");
  const [destination, setDestination] = useState("Oran");
  const [date, setDate] = useState(todayISO());
  const [travellers, setTravellers] = useState(1);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sameStop = origin.trim() !== "" && origin.trim().toLowerCase() === destination.trim().toLowerCase();

  function swap() {
    setOrigin(destination);
    setDestination(origin);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (sameStop) return;
    setBusy(true);
    setError(null);
    try {
      const booking = await api.createBooking({
        passenger_name: name.trim(),
        passenger_email: email.trim() || undefined,
        origin: origin.trim(),
        destination: destination.trim(),
        travel_date: date,
        quantity: travellers,
      });
      onBooked(booking);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn’t reach the booking service. Check that the stack is running.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="planner" onSubmit={submit} aria-labelledby="planner-title">
      <h1 id="planner-title">Where are you going?</h1>

      <div className="route">
        <div className="route-line" aria-hidden="true" />
        <label className="waypoint">
          <span className="waypoint-dot" aria-hidden="true" />
          <span className="waypoint-label">From</span>
          <input list="stations" value={origin} onChange={(e) => setOrigin(e.target.value)} required minLength={2} maxLength={80} />
        </label>
        <button type="button" className="swap" onClick={swap} aria-label="Swap departure and arrival">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4v14m0 0-3-3m3 3 3-3M17 20V6m0 0-3 3m3-3 3 3" /></svg>
        </button>
        <label className="waypoint">
          <span className="waypoint-dot end" aria-hidden="true" />
          <span className="waypoint-label">To</span>
          <input
            list="stations"
            value={destination}
            onChange={(e) => setDestination(e.target.value)}
            required
            minLength={2}
            maxLength={80}
            aria-invalid={sameStop}
          />
        </label>
        <datalist id="stations">
          {STATIONS.map((s) => <option key={s} value={s} />)}
        </datalist>
      </div>
      {sameStop && <p className="hint warn">Choose a different stop to arrive at.</p>}

      <div className="trip-grid">
        <label className="field">
          <span>Travel day</span>
          <input type="date" value={date} min={todayISO()} onChange={(e) => setDate(e.target.value)} required />
        </label>

        <div className="field">
          <span id="travellers-label">Travellers</span>
          <div className="stepper" role="group" aria-labelledby="travellers-label">
            <button type="button" onClick={() => setTravellers((n) => Math.max(1, n - 1))} disabled={travellers <= 1} aria-label="One fewer traveller">−</button>
            <output aria-live="polite">{travellers}</output>
            <button type="button" onClick={() => setTravellers((n) => Math.min(10, n + 1))} disabled={travellers >= 10} aria-label="One more traveller">+</button>
          </div>
        </div>

        <label className="field wide">
          <span>Name on the tickets</span>
          <input value={name} onChange={(e) => setName(e.target.value)} required minLength={2} maxLength={120} autoComplete="name" placeholder="Amina Benali" />
        </label>

        <label className="field wide">
          <span>Email for the receipt (optional)</span>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} autoComplete="email" />
        </label>
      </div>

      <div className="pay-row">
        <button className="pay" type="submit" disabled={busy || sameStop}>
          {busy ? "Issuing tickets…" : `Pay ${money(FARE_PER_TICKET * travellers, CURRENCY)}`}
        </button>
        <p className="hint">Payment is simulated. Each traveller gets a QR ticket valid on the chosen day only.</p>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}
