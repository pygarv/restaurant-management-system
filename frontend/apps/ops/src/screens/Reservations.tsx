import { useState } from "react";
import { timeOf } from "@rms/api";
import { Async, PageHead, Panel, Button, Chip, Field, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

const tone: Record<string, "cool" | "ok" | "bad" | "neutral" | "amber"> = { requested: "amber", confirmed: "cool", seated: "ok", no_show: "bad", cancelled: "neutral" };

export function Reservations() {
  const list = $api.useQuery("get", "/api/v1/reservations", { params: { query: {} } });
  const [message, setMessage] = useState("");
  const done = { onSuccess: () => { setMessage(""); refresh("/reservations", "/floor"); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
  const create = $api.useMutation("post", "/api/v1/reservations", done);
  const confirm = $api.useMutation("post", "/api/v1/reservations/{reservation_id}/confirm", done);
  const seat = $api.useMutation("post", "/api/v1/reservations/{reservation_id}/seat", done);
  const cancel = $api.useMutation("post", "/api/v1/reservations/{reservation_id}/cancel", done);
  const noShow = $api.useMutation("post", "/api/v1/reservations/{reservation_id}/no-show", done);

  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const when = new Date(`${String(f.get("date"))}T${String(f.get("time"))}`);
    create.mutate({ body: { name: String(f.get("name")), phone: String(f.get("phone")), guests: Number(f.get("guests")), starts_at: when.toISOString() } });
    e.currentTarget.reset();
  };
  const path = (id: string) => ({ params: { path: { reservation_id: id } } });
  const today = new Date().toISOString().slice(0, 10);
  return (
    <>
      <PageHead title="Reservations" sub="Upcoming bookings. A WhatsApp confirmation goes out when one is confirmed." />
      <div className="grid grid--side">
        <Panel title="Bookings" meta={`${list.data?.length ?? 0}`}>
          <Notice>{message}</Notice>
          <Async query={list} isEmpty={(l) => l.length === 0} emptyTitle="No bookings">
            {(rows) => (
              <table className="table">
                <thead><tr><th>When</th><th>Name</th><th className="num">Guests</th><th>Status</th><th></th></tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td className="measured instrument">{new Date(r.starts_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })} {timeOf(r.starts_at)}</td>
                      <td>{r.name}<br /><span className="muted xs measured">{r.phone}</span></td>
                      <td className="num">{r.guests}</td>
                      <td><Chip tone={tone[r.status] ?? "neutral"}>{r.status.replace("_", " ")}</Chip></td>
                      <td className="row">
                        {r.status === "requested" && <Button size="sm" variant="primary" onClick={() => confirm.mutate({ ...path(r.id), body: {} })}>Confirm</Button>}
                        {r.status === "confirmed" && <Button size="sm" onClick={() => seat.mutate({ ...path(r.id), body: {} })}>Seat</Button>}
                        {r.status === "confirmed" && <Button size="sm" variant="ghost" onClick={() => noShow.mutate(path(r.id))}>No show</Button>}
                        {(r.status === "requested" || r.status === "confirmed") && <Button size="sm" variant="ghost" onClick={() => cancel.mutate(path(r.id))}>Cancel</Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Async>
        </Panel>
        <Panel title="Add a booking">
          <form className="panel__body stack" onSubmit={submit} style={{ gap: "var(--space-xs)" }}>
            <Field label="Name" name="name" autoComplete="name" required />
            <Field label="Phone" name="phone" type="tel" inputMode="tel" required help="A confirmation goes out on WhatsApp." />
            <div className="grid grid--2"><Field label="Date" name="date" type="date" defaultValue={today} required /><Field label="Time" name="time" type="time" required /></div>
            <Field label="Guests" name="guests" type="number" inputMode="numeric" min={1} defaultValue={2} required />
            <Button type="submit" variant="primary" block disabled={create.isPending}>Hold a table</Button>
          </form>
        </Panel>
      </div>
    </>
  );
}
