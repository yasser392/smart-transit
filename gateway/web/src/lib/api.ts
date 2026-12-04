// Typed client for the gateway routes (/api/booking/*, /api/validation/*, /api/qr/version).

export type TicketStatus = "ISSUED" | "USED";

export interface Ticket {
  ticket_id: string;
  status: TicketStatus;
  travel_date: string;
  qr_token: string;
  qr_image_path: string;
  used_at: string | null;
  used_gate: string | null;
}

export interface Booking {
  booking_id: string;
  passenger_name: string;
  passenger_email: string | null;
  origin: string;
  destination: string;
  travel_date: string;
  quantity: number;
  created_at: string;
  payment: { status: string; amount: string; currency: string; reference: string };
  tickets: Ticket[];
}

export interface BookingRequest {
  passenger_name: string;
  passenger_email?: string;
  origin: string;
  destination: string;
  travel_date: string;
  quantity: number;
}

export type ValidationResult =
  | "ACCEPTED"
  | "ALREADY_USED"
  | "INVALID_QR"
  | "EXPIRED"
  | "NOT_YET_VALID"
  | "UNKNOWN_TICKET";

export interface Verdict {
  result: ValidationResult;
  valid: boolean;
  message: string;
  ticket_id: string | null;
  passenger_name: string | null;
  travel_date: string | null;
  gate_id: string;
  validated_at: string;
  first_used_at: string | null;
  first_used_gate: string | null;
}

export interface ValidationRecord {
  id: number;
  ticket_id: string | null;
  gate_id: string;
  result: ValidationResult | "ERROR";
  detail: string | null;
  validated_at: string;
}

export interface Stats {
  total: number;
  by_result: Partial<Record<ValidationResult, number>>;
  today_total: number;
  today_by_result: Partial<Record<ValidationResult, number>>;
}

export interface ServiceVersion {
  name: string;
  version: string | null; // null = unreachable
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function describe(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: (string | number)[]; msg?: string }) => {
        const field = String(d.loc?.[d.loc.length - 1] ?? "").replace(/_/g, " ");
        return field && field !== "body" ? `${field}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  if (status === 502 || status === 504) return "The service is restarting. Try again in a few seconds.";
  return `Request failed with status ${status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<{ status: number; body: T }> {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  const body = await res.json().catch(() => ({}));
  return { status: res.status, body: body as T };
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const { status, body } = await request<T>(path, init);
  if (status >= 400) throw new ApiError(status, describe(body, status));
  return body;
}

export const api = {
  createBooking: (req: BookingRequest) =>
    json<Booking>("/api/booking/bookings", { method: "POST", body: JSON.stringify(req) }),

  recentBookings: (limit = 6) => json<Booking[]>(`/api/booking/bookings?limit=${limit}`),

  ticket: (id: string) => json<Ticket>(`/api/booking/tickets/${encodeURIComponent(id)}`),

  qrImageUrl: (t: Ticket, boxSize = 8) => `/api/booking${t.qr_image_path}?box_size=${boxSize}`,

  /** Rejections (403/404/409) are normal verdicts, so they resolve rather than throw. */
  async validate(qrData: string, gateId: string): Promise<Verdict> {
    const { status, body } = await request<Verdict>("/api/validation/validate", {
      method: "POST",
      body: JSON.stringify({ qr_data: qrData, gate_id: gateId }),
    });
    if (body && typeof body === "object" && "result" in body) return body;
    throw new ApiError(status, describe(body, status));
  },

  validations: (limit = 40) => json<ValidationRecord[]>(`/api/validation/validations?limit=${limit}`),

  stats: () => json<Stats>("/api/validation/stats"),

  async versions(): Promise<ServiceVersion[]> {
    const services: [string, string][] = [
      ["Booking", "/api/booking/version"],
      ["Validation", "/api/validation/version"],
      ["QR signing", "/api/qr/version"],
    ];
    return Promise.all(
      services.map(async ([name, path]) => {
        try {
          return { name, version: (await json<{ version: string }>(path)).version };
        } catch {
          return { name, version: null };
        }
      }),
    );
  },
};
