import { useState } from "react";
import { useParams, Link } from "react-router-dom";
import { Search } from "lucide-react";
import { rupees } from "@rms/api";
import { Async, PageHead, Button, Panel, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

interface Line { itemId: string; variantId?: string; name: string; price: number; qty: number }

export function TableOrder() {
  const { table } = useParams();
  const menu = $api.useQuery("get", "/api/v1/menu");
  const floor = $api.useQuery("get", "/api/v1/floor");
  const info = floor.data?.tables.find((t) => t.table.id === table);
  const sessionId = info?.session?.id;
  const existing = $api.useQuery("get", "/api/v1/orders", { params: { query: { session_id: sessionId, limit: 50 } } }, { enabled: Boolean(sessionId) });
  const [cat, setCat] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [message, setMessage] = useState("");
  const place = $api.useMutation("post", "/api/v1/orders", {
    onSuccess: () => { setLines([]); setMessage(""); refresh("/orders", "/floor", "/kitchen"); },
    onError: (e) => setMessage(errorMessage(e)),
  });
  const after = { onSuccess: () => { setMessage(""); refresh("/orders", "/floor", "/kitchen"); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
  const cancelItem = $api.useMutation("post", "/api/v1/order-items/{item_id}/cancel", after);
  const cancelOrder = $api.useMutation("post", "/api/v1/orders/{order_id}/cancel", after);
  const reprint = $api.useMutation("post", "/api/v1/orders/{order_id}/reprint-kot", after);
  const ask = (what: string) => window.prompt(`Why is ${what} being cancelled?`)?.trim() || null;
  const total = lines.reduce((s, l) => s + l.price * l.qty, 0);
  const add = (l: Omit<Line, "qty">, d: number) =>
    setLines((all) => {
      const key = (x: { itemId: string; variantId?: string }) => `${x.itemId}/${x.variantId ?? ""}`;
      const found = all.find((x) => key(x) === key(l));
      if (!found) return d > 0 ? [...all, { ...l, qty: 1 }] : all;
      return all.map((x) => (key(x) === key(l) ? { ...x, qty: x.qty + d } : x)).filter((x) => x.qty > 0);
    });

  return (
    <>
      <PageHead title={`Table ${info?.table.number ?? ""}`} sub={<><Link to="/floor">Floor</Link>{info?.session?.guests ? `, ${info.session.guests} guests` : ""}.</>} />
      <Async query={menu}>
        {(categories) => {
          const active = cat ?? categories[0]?.id ?? null;
          const items = categories.filter((c) => c.id === active).flatMap((c) => c.items).filter((m) => m.name.toLowerCase().includes(q.toLowerCase()));
          return (
            <div className="grid grid--side">
              <div className="stack">
                <div className="row">
                  <div className="search" style={{ flex: 1, minWidth: 200 }}>
                    <Search aria-hidden="true" />
                    <input className="input" type="search" name="q" placeholder="Search" aria-label="Search dishes" value={q} onChange={(e) => setQ(e.target.value)} />
                  </div>
                  <div className="cats" role="group" aria-label="Categories" style={{ margin: 0, padding: 0 }}>
                    {categories.map((c) => <button key={c.id} type="button" aria-pressed={active === c.id} onClick={() => setCat(c.id)}>{c.name}</button>)}
                  </div>
                </div>
                <div className="panels" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))" }}>
                  {items.flatMap((m) => {
                    const options = m.variants.length > 0 ? m.variants.map((v) => ({ variantId: v.id, label: `${m.name} (${v.name})`, price: v.effective_price ?? v.price })) : [{ variantId: undefined, label: m.name, price: m.effective_price }];
                    return options.map((o) => (
                      <button key={`${m.id}/${o.variantId ?? ""}`} type="button" className="tbl" style={{ minHeight: 96, border: 0, borderRadius: 0 }} disabled={!m.orderable} onClick={() => add({ itemId: m.id, variantId: o.variantId, name: o.label, price: o.price }, 1)} aria-label={`Add ${o.label}`}>
                        <span className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} aria-hidden="true" />{o.label}</span>
                        <span className="tbl__meta"><span className="measured">{m.orderable ? rupees(o.price) : m.unavailable_reason ?? "Sold out"}</span>{lines.find((l) => l.itemId === m.id && l.variantId === o.variantId)?.qty && <span className="measured person">{lines.find((l) => l.itemId === m.id && l.variantId === o.variantId)?.qty}</span>}</span>
                      </button>
                    ));
                  })}
                </div>
              </div>
              <div className="stack">
                <Panel title="New order" meta={`${lines.length} items`}>
                  {lines.length === 0 ? (
                    <div className="state"><h3>Nothing added</h3><p className="small">Tap a dish to add it.</p></div>
                  ) : (
                    <ul className="ticket__lines">
                      {lines.map((l) => (
                        <li key={`${l.itemId}/${l.variantId ?? ""}`} style={{ gridTemplateColumns: "auto minmax(0, 1fr) auto" }}>
                          <div className="stepper"><button type="button" onClick={() => add(l, -1)} aria-label="Remove one">&minus;</button><output>{l.qty}</output><button type="button" onClick={() => add(l, 1)} aria-label="Add one">+</button></div>
                          <span>{l.name}</span>
                          <span className="measured">{rupees(l.price * l.qty)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="ticket__foot stack" style={{ gap: "var(--space-xs)" }}>
                    <Notice>{message}</Notice>
                    <div className="spread"><span className="muted small">Total before tax</span><span className="measured">{rupees(total)}</span></div>
                    <Button variant="primary" block disabled={total === 0 || place.isPending} onClick={() => place.mutate({ body: { table_id: table, items: lines.map((l) => ({ item_id: l.itemId, variant_id: l.variantId ?? null, quantity: l.qty })) } })}>Send to kitchen</Button>
                  </div>
                </Panel>
                <Panel title="Already ordered" meta={`${existing.data?.length ?? 0} tickets`}>
                  {!existing.data || existing.data.length === 0 ? <div className="state"><h3>No orders yet</h3></div> : (
                    <ul className="ticket__lines">
                      {existing.data.map((o) => (
                        <li key={o.id} style={{ display: "block" }}>
                          <div className="spread small"><strong>Order {o.number}</strong><span className="row"><Button size="sm" variant="ghost" onClick={() => reprint.mutate({ params: { path: { order_id: o.id } } })}>Reprint</Button>{o.status !== "cancelled" && o.status !== "served" && <Button size="sm" variant="ghost" onClick={() => { const r = ask(`order ${o.number}`); if (r) cancelOrder.mutate({ params: { path: { order_id: o.id } }, body: { reason: r } }); }}>Cancel order</Button>}</span></div>
                          {o.items.map((l) => (
                            <div key={l.id} className="spread small"><span><span className="ticket__qty">{l.quantity}</span> {l.name} <span className="muted xs">{l.status}</span></span>{["placed", "accepted", "preparing"].includes(l.status) && <Button size="sm" variant="ghost" onClick={() => { const r = ask(l.name); if (r) cancelItem.mutate({ params: { path: { item_id: l.id } }, body: { reason: r } }); }}>Cancel</Button>}</div>
                          ))}
                        </li>
                      ))}
                    </ul>
                  )}
                </Panel>
              </div>
            </div>
          );
        }}
      </Async>
    </>
  );
}
