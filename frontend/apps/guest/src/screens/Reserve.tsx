import { useState } from "react";
import { guestAuth } from "@rms/api";
import { Button, Field, Notice } from "@rms/ui";
import { $api, errorMessage } from "../api";

export function Reserve() {
  const session = guestAuth.use();
  const [outlet, setOutlet] = useState(session?.outlet.code ?? "");
  const [error, setError] = useState("");
  const book = $api.useMutation("post", "/api/v1/guest/reservations", { onError: (e) => setError(errorMessage(e)) });

  if (book.isSuccess) {
    return (
      <main className="guest__main">
        <h1>Request received.</h1>
        <p className="muted">We will confirm on WhatsApp within a few minutes.</p>
      </main>
    );
  }
  function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    const f = new FormData(e.currentTarget);
    const starts = new Date(`${String(f.get("date"))}T${String(f.get("time"))}`);
    book.mutate({ body: { outlet_code: outlet, name: String(f.get("name")), phone: String(f.get("phone")), guests: Number(f.get("guests")), starts_at: starts.toISOString() } });
  }
  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>Book a table</h1>
        <p className="muted">We confirm on WhatsApp within a few minutes.</p>
      </div>
      <form className="stack" onSubmit={submit}>
        {!session && <Field label="Restaurant code" name="outlet" required value={outlet} onChange={(e) => setOutlet(e.target.value.toUpperCase())} />}
        <Field label="Name" name="name" autoComplete="name" required />
        <Field label="Phone" name="phone" type="tel" inputMode="tel" autoComplete="tel" required />
        <div className="grid grid--2">
          <Field label="Date" name="date" type="date" required />
          <Field label="Time" name="time" type="time" required />
        </div>
        <Field label="Guests" name="guests" type="number" inputMode="numeric" min={1} max={20} defaultValue={2} />
        <Notice>{error}</Notice>
        <Button type="submit" variant="primary" size="lg" block disabled={book.isPending}>Request a table</Button>
      </form>
    </main>
  );
}
