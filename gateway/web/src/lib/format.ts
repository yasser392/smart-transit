import type { ValidationResult } from "./api";

export const STATIONS = [
  "Sidi Bel Abbès",
  "Oran",
  "Tlemcen",
  "Aïn Témouchent",
  "Mascara",
  "Saïda",
  "Mostaganem",
  "Relizane",
];

/** The UI copy is English, so dates and numbers follow it rather than the browser locale. */
export const LOCALE = "en-GB";

// Mirrors FARE_PER_TICKET in docker-compose.yml; used only for the price preview before paying.
export const FARE_PER_TICKET = 50;
export const CURRENCY = "DZD";

export type Signal = "go" | "hold" | "stop";

/** How each verdict reads at the gate: signal colour, headline, and a short reason. */
export const VERDICTS: Record<ValidationResult | "ERROR", { signal: Signal; headline: string; reason: string }> = {
  ACCEPTED: { signal: "go", headline: "Go through", reason: "Ticket accepted and marked as used." },
  ALREADY_USED: { signal: "hold", headline: "Already used", reason: "This ticket opened a gate before." },
  INVALID_QR: { signal: "stop", headline: "Not a valid ticket", reason: "The code wasn’t issued by Smart Transit or was altered." },
  EXPIRED: { signal: "stop", headline: "Ticket expired", reason: "Its travel date has passed." },
  NOT_YET_VALID: { signal: "stop", headline: "Not valid yet", reason: "This ticket is for a later day." },
  UNKNOWN_TICKET: { signal: "stop", headline: "Ticket not found", reason: "The code is genuine but no booking holds it." },
  ERROR: { signal: "stop", headline: "Reader error", reason: "The signing service didn’t answer." },
};

export function todayISO(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 10);
}

export function formatDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function shortId(id: string | null): string {
  return id ? id.slice(0, 8).toUpperCase() : "—";
}

export function money(amount: number | string, currency = CURRENCY): string {
  return `${Number(amount).toLocaleString(LOCALE, { maximumFractionDigits: 2 })} ${currency}`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}
