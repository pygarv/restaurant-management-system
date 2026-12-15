import { Button, Field } from "@rms/ui";

export function Reserve() {
  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>Book a table</h1>
        <p className="muted">We confirm on WhatsApp within a few minutes.</p>
      </div>
      <form className="stack" data-endpoint="" onSubmit={(e) => e.preventDefault()}>
        <Field label="Name" name="name" autoComplete="name" required />
        <Field label="Phone" name="phone" type="tel" inputMode="tel" autoComplete="tel" required />
        <div className="grid grid--2">
          <Field label="Date" name="date" type="date" required />
          <Field label="Time" name="time" type="time" required />
        </div>
        <Field label="Guests" name="guests" type="number" inputMode="numeric" min={1} max={20} defaultValue={2} />
        <Button type="submit" variant="primary" size="lg" block>Request a table</Button>
      </form>
    </main>
  );
}
