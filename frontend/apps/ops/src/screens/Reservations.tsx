import { reservations } from "@rms/data";
import { PageHead, Panel, Button, Chip, Field } from "@rms/ui";

const tone = { confirmed: "cool", seated: "ok", "no-show": "bad", cancelled: "neutral" } as const;

export function Reservations() {
  return (
    <>
      <PageHead title="Reservations" sub="Tonight. Tables 6 and 12 are held." actions={<Button variant="primary">New reservation</Button>} />
      <div className="grid grid--side">
        <Panel title="Tonight" meta={`${reservations.length} bookings, 17 guests`}>
          <table className="table">
            <thead><tr><th>Time</th><th>Name</th><th className="num">Guests</th><th>Table</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {reservations.map((r) => (
                <tr key={r.id}>
                  <td className="measured instrument">{r.time}</td>
                  <td>{r.name}<br /><span className="muted xs measured">{r.phone}</span></td>
                  <td className="num">{r.guests}</td>
                  <td className="measured">{r.table ?? "unassigned"}</td>
                  <td><Chip tone={tone[r.status]}>{r.status}</Chip></td>
                  <td>{r.status === "confirmed" && <Button size="sm">Seat</Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="Add a booking">
          <form className="panel__body stack" data-endpoint="" onSubmit={(e) => e.preventDefault()} style={{ gap: "var(--space-xs)" }}>
            <Field label="Name" name="name" autoComplete="name" />
            <Field label="Phone" name="phone" type="tel" inputMode="tel" help="A confirmation goes out on WhatsApp." />
            <div className="grid grid--2"><Field label="Time" name="time" type="time" /><Field label="Guests" name="guests" type="number" inputMode="numeric" min={1} /></div>
            <Button type="submit" variant="primary" block>Hold a table</Button>
          </form>
        </Panel>
      </div>
    </>
  );
}
