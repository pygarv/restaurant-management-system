import { useState } from "react";
import { dateOf, rupees } from "@rms/api";
import { Async, PageHead, Panel, Chip, Stat, Field, Button, Notice } from "@rms/ui";
import { $api, errorMessage, refresh, useLoose } from "../api";

function Detail({ id, onClose }: { id: string; onClose: () => void }) {
  const c = $api.useQuery("get", "/api/v1/customers/{customer_id}", { params: { path: { customer_id: id } } });
  const [message, setMessage] = useState("");
  const done = { onSuccess: () => { setMessage(""); refresh("/customers"); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
  const path = { params: { path: { customer_id: id } } };
  const topup = $api.useMutation("post", "/api/v1/customers/{customer_id}/wallet/topup", done);
  const points = $api.useMutation("post", "/api/v1/customers/{customer_id}/points", done);
  const consent = $api.useMutation("post", "/api/v1/customers/{customer_id}/consent", done);
  return (
    <Panel title="Guest" actions={<Button size="sm" onClick={onClose}>Close</Button>}>
      <Async query={c}>
        {(g) => (
          <div className="panel__body stack">
            <div className="readings"><Stat label="Points" value={g.points} /><Stat label="Wallet" value={rupees(g.wallet)} /><Stat label="Visits" value={g.visits} /></div>
            <p className="small muted">{g.name ?? "Guest"}, {g.phone}. Last visit {dateOf(g.last_visit_at)}.</p>
            <Notice>{message}</Notice>
            <form className="row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); topup.mutate({ ...path, body: { amount: Math.round(Number(f.get("amount")) * 100), method: String(f.get("method")) } }); e.currentTarget.reset(); }}>
              <Field label="Wallet top-up in rupees" name="amount" type="number" min={1} required />
              <label className="small">Paid by <select name="method" className="input"><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option></select></label>
              <Button type="submit" size="sm">Top up</Button>
            </form>
            <form className="row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); points.mutate({ ...path, body: { delta: Number(f.get("delta")), reason: String(f.get("reason")) } }); e.currentTarget.reset(); }}>
              <Field label="Adjust points (use a minus to remove)" name="delta" type="number" required /><Field label="Reason" name="reason" required />
              <Button type="submit" size="sm">Adjust</Button>
            </form>
            <Button size="sm" onClick={() => consent.mutate({ ...path, body: { granted: false, source: "staff" } })}>Record opt-out (guest said stop)</Button>
            <h3>Points history</h3>
            <table className="table"><tbody>{g.points_ledger.slice(0, 8).map((l) => <tr key={l.id}><td className="measured instrument">{dateOf(l.created_at)}</td><td>{l.reason}</td><td className="num">{l.delta > 0 ? "+" : ""}{l.delta}</td></tr>)}</tbody></table>
          </div>
        )}
      </Async>
    </Panel>
  );
}

function Feedback() {
  const list = $api.useQuery("get", "/api/v1/feedback", { params: { query: { limit: 20 } } });
  return (
    <Panel title="Feedback">
      <Async query={list} isEmpty={(l) => l.length === 0} emptyTitle="No feedback yet">
        {(l) => <table className="table"><tbody>{l.map((f) => <tr key={f.id}><td className="measured instrument">{dateOf(f.created_at)}</td><td><Chip tone={f.rating <= 2 ? "bad" : f.rating >= 4 ? "ok" : "amber"}>{f.rating} of 5</Chip></td><td>{f.comment}</td></tr>)}</tbody></table>}
      </Async>
    </Panel>
  );
}

interface Customer { id: string; name: string | null; phone: string; visits: number; last_visit_at: string | null; lifetime_spend: number; tier: string | null; whatsapp_opt_in: boolean; points: number }
interface Summary { total: number; opted_in: number; new: number; active: number; returning: number }

export function Customers() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const list = useLoose<{ items: Customer[]; total: number }>("/api/v1/customers", { q: q || undefined, limit: 50 });
  const summary = useLoose<Summary>("/api/v1/reports/customers");
  return (
    <>
      <PageHead title="Customers" sub="Captured at billing. Phone numbers stay masked below manager." />
      <div className="stack">
        <Async query={summary}>
          {(s) => (
            <div className="readings">
              <Stat label="Profiles" value={s.total} />
              <Stat label="With consent" value={s.total ? `${Math.round((s.opted_in / s.total) * 100)}%` : "0%"} />
              <Stat label="New, last 7 days" value={s.new} />
              <Stat label="Returning" value={s.returning} />
            </div>
          )}
        </Async>
        <Panel title="Guests" meta={list.data ? `${list.data.total} total` : ""} actions={<Field label="Search" name="q" type="search" value={q} onChange={(e) => setQ(e.target.value)} />}>
          <Async query={list} isEmpty={(l) => l.items.length === 0} emptyTitle="No customers found">
            {(l) => (
              <table className="table">
                <thead><tr><th>Name</th><th>Phone</th><th className="num">Visits</th><th>Last visit</th><th className="num">Spend</th><th>Tier</th><th>WhatsApp</th></tr></thead>
                <tbody>
                  {l.items.map((c) => (
                    <tr key={c.id} onClick={() => setOpen(c.id)} style={{ cursor: "pointer" }}>
                      <td><button type="button" className="link" onClick={() => setOpen(c.id)}>{c.name ?? "Guest"}</button></td><td className="measured muted">{c.phone}</td><td className="num">{c.visits}</td>
                      <td className="measured instrument">{dateOf(c.last_visit_at)}</td><td className="num">{rupees(c.lifetime_spend)}</td>
                      <td>{c.tier && <Chip tone={c.tier === "Gold" || c.tier === "Platinum" ? "amber" : "cool"}>{c.tier}</Chip>}</td>
                      <td>{c.whatsapp_opt_in ? <Chip tone="ok">Opted in</Chip> : <Chip>No consent</Chip>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Async>
        </Panel>
        {open && <Detail id={open} onClose={() => setOpen(null)} />}
        <Feedback />
      </div>
    </>
  );
}
