import { api, type Booking, type Ticket } from "../lib/api";
import { formatDay, formatTime, money, shortId } from "../lib/format";

interface Props {
  booking: Booking;
  ticket: Ticket;
  index: number;
  onPresent: (ticket: Ticket) => void;
}

export function TicketStub({ booking, ticket, index, onPresent }: Props) {
  const used = ticket.status === "USED";
  const perTicket = Number(booking.payment.amount) / booking.quantity;

  return (
    <article className={`stub${used ? " is-used" : ""}`} aria-label={`Ticket ${index + 1} of ${booking.quantity}`}>
      <div className="stub-route">
        <span>{booking.origin}</span>
        <svg viewBox="0 0 60 12" aria-hidden="true" preserveAspectRatio="none">
          <line x1="4" y1="6" x2="56" y2="6" />
          <circle cx="4" cy="6" r="3.5" />
          <circle cx="56" cy="6" r="3.5" />
        </svg>
        <span>{booking.destination}</span>
      </div>

      <div className="stub-body">
        <img src={api.qrImageUrl(ticket)} alt={`QR code for ticket ${shortId(ticket.ticket_id)}`} width={148} height={148} />
        <dl>
          <div><dt>Passenger</dt><dd>{booking.passenger_name}</dd></div>
          <div><dt>Valid on</dt><dd>{formatDay(ticket.travel_date)}</dd></div>
          <div><dt>Fare</dt><dd>{money(perTicket, booking.payment.currency)}</dd></div>
          <div><dt>Ticket</dt><dd className="print">{shortId(ticket.ticket_id)}</dd></div>
        </dl>
        {used && (
          <p className="stamp" role="status">
            Used
            <small>
              {ticket.used_gate?.replace("GATE-", "Gate ")}
              {ticket.used_at && `, ${formatTime(ticket.used_at).slice(0, 5)}`}
            </small>
          </p>
        )}
      </div>

      <div className="stub-tear" aria-hidden="true" />

      <footer className="stub-foot">
        <span className="print">{booking.payment.reference}</span>
        <div className="stub-actions">
          <a href={api.qrImageUrl(ticket, 14)} download={`ticket-${shortId(ticket.ticket_id)}.png`}>Save QR</a>
          <button type="button" onClick={() => onPresent(ticket)} disabled={used}>
            {used ? "Already scanned" : "Show at the gate"}
          </button>
        </div>
      </footer>
    </article>
  );
}
