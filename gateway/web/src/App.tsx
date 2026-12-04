import { useCallback, useState } from "react";
import { GateActivity } from "./components/GateActivity";
import { GateReader } from "./components/GateReader";
import { RoutePlanner } from "./components/RoutePlanner";
import { StatusStrip } from "./components/StatusStrip";
import { TicketStub } from "./components/TicketStub";
import { api, type Booking, type Ticket, type Verdict } from "./lib/api";
import { formatDay, money, plural } from "./lib/format";

export function App() {
  const [booking, setBooking] = useState<Booking | null>(null);
  const [presented, setPresented] = useState<{ token: string; nonce: number } | null>(null);
  const [scans, setScans] = useState(0);

  const present = useCallback((t: Ticket) => {
    setPresented({ token: t.qr_token, nonce: Date.now() });
    document.getElementById("qr-code")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, []);

  const onValidated = useCallback(
    async (v: Verdict) => {
      setScans((n) => n + 1);
      // If the scanned ticket is on screen, re-read it so its stub gets stamped.
      const mine = booking?.tickets.find((t) => t.ticket_id === v.ticket_id);
      if (!mine) return;
      try {
        const fresh = await api.ticket(mine.ticket_id);
        setBooking((b) => b && { ...b, tickets: b.tickets.map((t) => (t.ticket_id === fresh.ticket_id ? fresh : t)) });
      } catch {
        /* stub keeps its previous state */
      }
    },
    [booking],
  );

  return (
    <>
      <StatusStrip />
      <main className="concourse">
        <div className="booking-side">
          <RoutePlanner onBooked={setBooking} />

          <section className="wallet" aria-labelledby="wallet-title" aria-live="polite">
            <h2 id="wallet-title" className="visually-hidden">Your tickets</h2>
            {booking ? (
              <>
                <p className="wallet-note">
                  {plural(booking.quantity, "ticket")} for {formatDay(booking.travel_date)}, paid{" "}
                  {money(booking.payment.amount, booking.payment.currency)}. Each one opens a gate once.
                </p>
                <div className="stubs">
                  {booking.tickets.map((t, i) => (
                    <TicketStub key={t.ticket_id} booking={booking} ticket={t} index={i} onPresent={present} />
                  ))}
                </div>
              </>
            ) : (
              <p className="wallet-empty">Your tickets will appear here after you pay.</p>
            )}
          </section>
        </div>

        <div className="gate-side">
          <GateReader presented={presented} onValidated={onValidated} />
        </div>

        <GateActivity version={scans} />
      </main>
    </>
  );
}
