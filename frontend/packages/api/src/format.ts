const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

/** Paise to a rupee string. */
export function rupees(paise: number): string {
  return inr.format(paise / 100);
}

export function timeOf(iso: string | null | undefined): string {
  if (!iso) return "n/a";
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function dateOf(iso: string | null | undefined): string {
  if (!iso) return "n/a";
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function minutesSince(iso: string, now: number = Date.now()): number {
  return Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60000));
}
