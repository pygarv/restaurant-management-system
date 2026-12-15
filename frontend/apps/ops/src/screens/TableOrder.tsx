import { useState } from "react";
import { useParams, Link } from "react-router-dom";
import { Search } from "lucide-react";
import { categories, menu, rupees, orders, itemById } from "@rms/data";
import { PageHead, Button, Panel } from "@rms/ui";

export function TableOrder() {
  const { table } = useParams();
  const [cat, setCat] = useState<string>("Starters");
  const [q, setQ] = useState("");
  const [lines, setLines] = useState<Record<string, number>>({});
  const existing = orders.filter((o) => String(o.table) === table);
  const items = menu.filter((m) => m.category === cat && m.name.toLowerCase().includes(q.toLowerCase()));
  const total = Object.entries(lines).reduce((s, [id, n]) => s + itemById(id).price * n, 0);
  const add = (id: string, d: number) => setLines((l) => { const n = (l[id] ?? 0) + d; const c = { ...l }; if (n <= 0) delete c[id]; else c[id] = n; return c; });

  return (
    <>
      <PageHead title={`Table ${table}`} sub={<><Link to="/floor">Floor</Link>, 4 guests, seated <span className="measured instrument">20:10</span>.</>} />
      <div className="grid grid--side">
        <div className="stack">
          <div className="row">
            <div className="search" style={{ flex: 1, minWidth: 200 }}>
              <Search aria-hidden="true" />
              <input className="input" type="search" name="q" placeholder="Search" aria-label="Search dishes" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            <div className="cats" role="group" aria-label="Categories" style={{ margin: 0, padding: 0 }}>
              {categories.map((c) => <button key={c} type="button" aria-pressed={cat === c} onClick={() => setCat(c)}>{c}</button>)}
            </div>
          </div>
          <div className="panels" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))" }}>
            {items.map((m) => (
              <button key={m.id} type="button" className="tbl" style={{ minHeight: 96, border: 0, borderRadius: 0 }} disabled={!m.available} onClick={() => add(m.id, 1)} aria-label={`Add ${m.name}`}>
                <span className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} aria-hidden="true" />{m.name}</span>
                <span className="tbl__meta"><span className="measured">{m.available ? rupees(m.price) : "Sold out"}</span>{lines[m.id] && <span className="measured person">{lines[m.id]}</span>}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="stack">
          <Panel title="New order" meta={`${Object.keys(lines).length} items`}>
            {Object.keys(lines).length === 0 ? (
              <div className="state"><h3>Nothing added</h3><p className="small">Tap a dish to add it.</p></div>
            ) : (
              <ul className="ticket__lines">
                {Object.entries(lines).map(([id, n]) => (
                  <li key={id} style={{ gridTemplateColumns: "auto minmax(0, 1fr) auto" }}>
                    <div className="stepper"><button type="button" onClick={() => add(id, -1)} aria-label="Remove one">&minus;</button><output>{n}</output><button type="button" onClick={() => add(id, 1)} aria-label="Add one">+</button></div>
                    <span>{itemById(id).name}</span>
                    <span className="measured">{rupees(itemById(id).price * n)}</span>
                  </li>
                ))}
              </ul>
            )}
            <div className="ticket__foot stack" style={{ gap: "var(--space-xs)" }}>
              <div className="spread"><span className="muted small">Total</span><span className="measured">{rupees(total)}</span></div>
              <Button variant="primary" block disabled={total === 0}>Send to kitchen</Button>
            </div>
          </Panel>
          <Panel title="Already ordered" meta={`${existing.length} tickets`}>
            {existing.length === 0 ? <div className="state"><h3>No orders yet</h3></div> : (
              <ul className="ticket__lines">
                {existing.flatMap((o) => o.lines.map((l) => <li key={o.id + l.itemId}><span className="ticket__qty">{l.qty}</span><span>{itemById(l.itemId).name} <span className="muted xs">{o.status}</span></span></li>))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
