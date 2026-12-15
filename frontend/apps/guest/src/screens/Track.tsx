import { useState } from "react";
import { useParams } from "react-router-dom";
import { Bell, Droplets, Receipt } from "lucide-react";
import { itemById, rupees } from "@rms/data";
import { Button, LinkButton } from "@rms/ui";
import { useSession } from "../session";

const steps = [
  { key: "placed", label: "Received" },
  { key: "preparing", label: "Preparing" },
  { key: "ready", label: "Ready" },
  { key: "served", label: "Served" },
] as const;

export function Track() {
  const { id } = useParams();
  const { placed, advance } = useSession();
  const [request, setRequest] = useState<string | null>(null);
  const order = placed.find((o) => o.id === id);

  if (!order) {
    return (
      <main className="guest__main">
        <h1>No order here</h1>
        <p className="muted">This link does not match an order at your table.</p>
        <LinkButton to="/menu" variant="primary">Open the menu</LinkButton>
      </main>
    );
  }

  const idx = steps.findIndex((s) => s.key === order.status);
  const total = order.lines.reduce((s, l) => s + itemById(l.itemId).price * l.qty, 0);

  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>{idx >= 2 ? "Ready. Coming to you." : idx === 1 ? "Being cooked now." : "Order received."}</h1>
        <p className="muted">Ready in about <span className="measured instrument">{Math.max(2, 14 - idx * 5)} min</span>. The kitchen can see your notes.</p>
      </div>

      <ol className="trail" aria-label="Order progress">
        {steps.map((s, i) => (
          <li key={s.key} data-done={i < idx} aria-current={i === idx ? "step" : undefined}>{s.label}</li>
        ))}
      </ol>

      <section className="panel" aria-label="Order">
        <header className="panel__head">
          <h2>Order <span className="measured instrument">{order.id}</span></h2>
          <small className="measured">{rupees(total)}</small>
        </header>
        <ul className="ticket__lines">
          {order.lines.map((l) => (
            <li key={l.itemId}>
              <span className="ticket__qty">{l.qty}</span>
              <span>{itemById(l.itemId).name}{l.note && <span className="ticket__note">{l.note}</span>}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="stack" aria-label="Need something" style={{ gap: "var(--space-xs)" }}>
        <h2>Need something?</h2>
        <div className="choice">
          <button type="button" aria-pressed={request === "waiter"} onClick={() => setRequest("waiter")}><Bell aria-hidden="true" />Call waiter</button>
          <button type="button" aria-pressed={request === "water"} onClick={() => setRequest("water")}><Droplets aria-hidden="true" />Water</button>
          <button type="button" aria-pressed={request === "bill"} onClick={() => setRequest("bill")}><Receipt aria-hidden="true" />Bill</button>
        </div>
        {request && <p className="small muted" role="status">Someone is on the way. Sent at <span className="measured instrument">{new Date().toTimeString().slice(0, 5)}</span>.</p>}
      </section>

      <div className="row">
        <LinkButton to="/menu">Order more</LinkButton>
        <LinkButton to="/bill" variant="primary">Pay the bill</LinkButton>
        <Button variant="ghost" size="sm" onClick={advance}>Demo: advance status</Button>
      </div>
    </main>
  );
}
