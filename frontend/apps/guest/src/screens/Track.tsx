import { Bell, Droplets, Receipt } from "lucide-react";
import { rupees } from "@rms/api";
import { Async, Notice, LinkButton } from "@rms/ui";
import { useState } from "react";
import { $api, errorMessage } from "../api";

const steps = [
  { key: "placed", label: "Received" },
  { key: "accepted", label: "Accepted" },
  { key: "preparing", label: "Preparing" },
  { key: "ready", label: "Ready" },
  { key: "served", label: "Served" },
] as const;

type Kind = "waiter" | "water" | "bill";

function Requests() {
  const [sent, setSent] = useState<Kind | null>(null);
  const [error, setError] = useState("");
  const send = $api.useMutation("post", "/api/v1/guest/requests", {
    onSuccess: (_d, v) => { setError(""); setSent(v.body.kind as Kind); },
    onError: (e) => setError(errorMessage(e)),
  });
  const ask = (kind: Kind) => send.mutate({ body: { kind } });
  return (
    <section className="stack" aria-label="Need something" style={{ gap: "var(--space-xs)" }}>
      <h2>Need something?</h2>
      <div className="choice">
        <button type="button" disabled={send.isPending} onClick={() => ask("waiter")}><Bell aria-hidden="true" />Call waiter</button>
        <button type="button" disabled={send.isPending} onClick={() => ask("water")}><Droplets aria-hidden="true" />Water</button>
        <button type="button" disabled={send.isPending} onClick={() => ask("bill")}><Receipt aria-hidden="true" />Bill</button>
      </div>
      <Notice tone="ok">{sent ? "Someone is on the way." : ""}</Notice>
      <Notice>{error}</Notice>
    </section>
  );
}

export function Track() {
  const orders = $api.useQuery("get", "/api/v1/guest/orders");
  return (
    <main className="guest__main">
      <h1>Your orders</h1>
      <Async query={orders} isEmpty={(o) => o.length === 0} emptyTitle="Nothing ordered yet" emptyBody="Pick a few dishes from the menu.">
        {(list) => list.map((order) => {
          const live = order.items.filter((i) => i.status !== "cancelled");
          const idx = Math.min(...live.map((i) => steps.findIndex((s) => s.key === i.status)).filter((n) => n >= 0), steps.length - 1);
          return (
            <section key={order.id} className="stack" style={{ gap: "var(--space-sm)" }}>
              <ol className="trail" aria-label={`Order ${order.number} progress`}>
                {steps.map((s, i) => <li key={s.key} data-done={i < idx} aria-current={i === idx ? "step" : undefined}>{s.label}</li>)}
              </ol>
              <div className="panel">
                <header className="panel__head"><h2>Order <span className="measured instrument">#{order.number}</span></h2><small className="measured">{rupees(order.subtotal)}</small></header>
                <ul className="ticket__lines">
                  {order.items.map((l) => (
                    <li key={l.id}>
                      <span className="ticket__qty">{l.quantity}</span>
                      <span>{l.name}{l.variant_name ? ` (${l.variant_name})` : ""}{l.note && <span className="ticket__note">{l.note}</span>}</span>
                      <small className="muted">{l.status}</small>
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          );
        })}
      </Async>
      <Requests />
      <div className="row">
        <LinkButton to="/menu">Order more</LinkButton>
        <LinkButton to="/bill" variant="primary">Pay the bill</LinkButton>
      </div>
    </main>
  );
}
