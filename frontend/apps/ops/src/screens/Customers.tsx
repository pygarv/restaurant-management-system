import { useState } from "react";
import { dateOf, rupees } from "@rms/api";
import { Async, PageHead, Panel, Chip, Stat, Field } from "@rms/ui";
import { useLoose } from "../api";

interface Customer { id: string; name: string | null; phone: string; visits: number; last_visit_at: string | null; lifetime_spend: number; tier: string | null; whatsapp_opt_in: boolean; points: number }
interface Summary { total: number; opted_in: number; new: number; active: number; returning: number }

export function Customers() {
  const [q, setQ] = useState("");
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
                    <tr key={c.id}>
                      <td>{c.name ?? "Guest"}</td><td className="measured muted">{c.phone}</td><td className="num">{c.visits}</td>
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
      </div>
    </>
  );
}
