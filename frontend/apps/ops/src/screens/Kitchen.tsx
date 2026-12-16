import { useState } from "react";
import { Link } from "react-router-dom";
import { Async, Button, Segmented, Notice, ThemeToggle } from "@rms/ui";
import { $api, errorMessage, refresh, send } from "../api";

type Column = { key: string; label: string; to?: "preparing" | "ready"; action: string };
const cols: Column[] = [
  { key: "accepted", label: "New", to: "preparing", action: "Start" },
  { key: "preparing", label: "Preparing", to: "ready", action: "Ready" },
  { key: "ready", label: "Ready", action: "Picked up" },
];

export function Kitchen() {
  const [station, setStation] = useState("all");
  const [message, setMessage] = useState("");
  const stations = $api.useQuery("get", "/api/v1/stations");
  const board = $api.useQuery("get", "/api/v1/kitchen/board", { params: { query: { station_id: station === "all" ? undefined : station } } });
  const advance = $api.useMutation("post", "/api/v1/kitchen/tickets/{order_id}/advance", {
    onSuccess: () => refresh("/kitchen"),
    onError: (e) => setMessage(errorMessage(e)),
  });
  const pickUp = async (ids: string[]) => {
    try {
      for (const id of ids) await send("POST", `/api/v1/order-items/${id}/status`, { status: "served" });
      refresh("/kitchen", "/orders");
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };
  return (
    <main className="shell__main" style={{ minHeight: "100dvh" }}>
      <div className="page-head">
        <div><h1>Kitchen</h1><p>{board.data ? `${board.data.tickets.length} open tickets. Red after ${board.data.target_minutes} minutes.` : "Loading tickets."}</p></div>
        <div className="page-head__actions">
          <ThemeToggle />
          <Segmented label="Station" value={station} onChange={setStation} options={[{ value: "all", label: "All" }, ...(stations.data ?? []).map((s) => ({ value: s.id, label: s.name }))]} />
          <Link to="/floor" className="btn btn--ghost">Exit</Link>
        </div>
      </div>
      <Notice>{message}</Notice>
      <Async query={board}>
        {(b) => (
          <div className="board">
            {cols.map((c) => {
              // A ticket sits in the column of its least advanced live item.
              const list = b.tickets.filter((t) => {
                const live = t.items.filter((i) => i.status !== "served" && i.status !== "cancelled");
                const order = ["placed", "accepted", "preparing", "ready"];
                const first = live.map((i) => i.status).sort((x, y) => order.indexOf(x) - order.indexOf(y))[0];
                return (first === "placed" ? "accepted" : first) === c.key;
              });
              return (
                <section key={c.key} className="board__col" aria-label={c.label}>
                  <div className="board__colhead"><h2>{c.label}</h2><span className="measured muted">{list.length}</span></div>
                  {list.length === 0 && <p className="muted small" style={{ padding: "var(--space-md) var(--space-2xs)" }}>Nothing here.</p>}
                  {list.map((t) => (
                    <article key={t.order_id} className={`ticket${t.overdue ? " ticket--late" : c.key === "accepted" ? " ticket--new" : ""}`}>
                      <header className="ticket__head">
                        <span className="ticket__table">{t.table_number ?? "#"}</span>
                        <span className="measured"><span className={t.overdue ? "person" : "instrument"}>{t.age_minutes} min</span> <span className="muted">#{t.number}</span></span>
                      </header>
                      <ul className="ticket__lines">
                        {t.items.filter((i) => i.status !== "served" && i.status !== "cancelled").map((i) => <li key={i.id}><span className="ticket__qty">{i.quantity}</span><span>{i.name}{i.variant_name ? ` (${i.variant_name})` : ""}{i.note && <span className="ticket__note">{i.note}</span>}</span></li>)}
                      </ul>
                      <div className="ticket__foot">
                        <Button variant={c.key === "accepted" ? "primary" : "secondary"} size="lg" block disabled={advance.isPending} onClick={() => (c.to ? advance.mutate({ params: { path: { order_id: t.order_id } }, body: { to: c.to, station_id: station === "all" ? null : station } }) : void pickUp(t.items.filter((i) => i.status === "ready").map((i) => i.id)))}>{c.action}</Button>
                      </div>
                    </article>
                  ))}
                </section>
              );
            })}
          </div>
        )}
      </Async>
    </main>
  );
}
