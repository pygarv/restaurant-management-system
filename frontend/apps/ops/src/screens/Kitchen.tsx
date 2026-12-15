import { useState } from "react";
import { Link } from "react-router-dom";
import { orders as seed, itemById, type Order, type OrderStatus } from "@rms/data";
import { Button, Segmented } from "@rms/ui";

const cols: { key: OrderStatus; label: string; next?: OrderStatus; action?: string }[] = [
  { key: "placed", label: "New", next: "preparing", action: "Start" },
  { key: "preparing", label: "Preparing", next: "ready", action: "Ready" },
  { key: "ready", label: "Ready", next: "served", action: "Picked up" },
];

export function Kitchen() {
  const [orders, setOrders] = useState<Order[]>(seed);
  const [station, setStation] = useState<"All" | "Tandoor" | "Curry">("All");
  const move = (id: string, status: OrderStatus) => setOrders((o) => o.map((x) => (x.id === id ? { ...x, status } : x)));
  const shown = orders.filter((o) => station === "All" || o.station === station);
  return (
    <main className="shell__main" style={{ minHeight: "100dvh" }}>
      <div className="page-head">
        <div><h1>Kitchen</h1><p>{shown.filter((o) => o.status !== "served").length} open tickets. Red after 15 minutes.</p></div>
        <div className="page-head__actions">
          <Segmented label="Station" value={station} onChange={setStation} options={[{ value: "All", label: "All" }, { value: "Tandoor", label: "Tandoor" }, { value: "Curry", label: "Curry" }]} />
          <Link to="/floor" className="btn btn--ghost">Exit</Link>
        </div>
      </div>
      <div className="board">
        {cols.map((c) => {
          const list = shown.filter((o) => o.status === c.key);
          return (
            <section key={c.key} className="board__col" aria-label={c.label}>
              <div className="board__colhead"><h2>{c.label}</h2><span className="measured muted">{list.length}</span></div>
              {list.length === 0 && <p className="muted small" style={{ padding: "var(--space-md) var(--space-2xs)" }}>Nothing here.</p>}
              {list.map((o) => (
                <article key={o.id} className={`ticket${o.minutesAgo > 15 ? " ticket--late" : o.status === "placed" ? " ticket--new" : ""}`}>
                  <header className="ticket__head">
                    <span className="ticket__table">{o.table}</span>
                    <span className="measured"><span className={o.minutesAgo > 15 ? "person" : "instrument"}>{o.minutesAgo} min</span> <span className="muted">{o.station}</span></span>
                  </header>
                  <ul className="ticket__lines">
                    {o.lines.map((l) => <li key={l.itemId}><span className="ticket__qty">{l.qty}</span><span>{itemById(l.itemId).name}{l.note && <span className="ticket__note">{l.note}</span>}</span></li>)}
                  </ul>
                  {c.next && <div className="ticket__foot"><Button variant={c.key === "placed" ? "primary" : "secondary"} size="lg" block onClick={() => move(o.id, c.next!)}>{c.action}</Button></div>}
                </article>
              ))}
            </section>
          );
        })}
      </div>
    </main>
  );
}
