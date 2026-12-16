import { Link } from "react-router-dom";
import { rupees, minutesSince } from "@rms/api";
import { Async, PageHead, Panel, Stat, Chip, Bars, LinkButton } from "@rms/ui";
import { $api, useLoose } from "../api";

interface Dash {
  day: string;
  bills: number;
  sales: number;
  avg_bill: number;
  last_week: { bills: number; sales: number };
  by_hour: { key: string; bills: number }[];
  top_items: { item: string; quantity: number; revenue: number }[];
  live_orders: number;
  open_bills: number;
  open_requests: number;
  low_stock: number;
  campaigns_to_approve: number;
}

function change(now: number, before: number): string {
  if (before === 0) return now === 0 ? "Same" : "New";
  const pct = Math.round(((now - before) / before) * 100);
  return `${pct >= 0 ? "+" : ""}${pct}%`;
}

export function Dashboard() {
  const dash = useLoose<Dash>("/api/v1/reports/dashboard");
  const orders = $api.useQuery("get", "/api/v1/orders", { params: { query: { active: true, limit: 30 } } });
  return (
    <>
      <PageHead title="Today" sub="Paid sales and live work for this business day." actions={<LinkButton to="/kitchen">Open kitchen screen</LinkButton>} />
      <Async query={dash}>
        {(d) => (
          <div className="stack">
            <div className="readings">
              <Stat label="Sales, paid" value={rupees(d.sales)} />
              <Stat label="Bills paid" value={d.bills} />
              <Stat label="Average bill" value={rupees(d.avg_bill)} />
              <Stat label="Vs last week" value={change(d.sales, d.last_week.sales)} />
              <Stat label="Live orders" value={d.live_orders} />
              <Stat label="Open bills" value={d.open_bills} />
            </div>
            <div className="grid grid--side">
              <Panel title="Live orders" meta={`${d.live_orders} open`} actions={<Link to="/floor" className="small">Floor</Link>}>
                <Async query={orders} isEmpty={(o) => o.length === 0} emptyTitle="No open orders">
                  {(list) => (
                    <table className="table">
                      <thead><tr><th>Table</th><th>Items</th><th>Status</th><th className="num">Minutes</th></tr></thead>
                      <tbody>
                        {list.map((o) => {
                          const age = minutesSince(o.created_at);
                          return (
                            <tr key={o.id}>
                              <td className="measured">{o.table_number ?? "n/a"}</td>
                              <td>{o.items.map((l) => `${l.quantity} ${l.name}`).join(", ")}</td>
                              <td><Chip tone={o.status === "ready" ? "ok" : o.status === "preparing" ? "cool" : "amber"}>{o.status}</Chip></td>
                              <td className={`num${age > 15 ? " person" : ""}`}>{age}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </Async>
              </Panel>
              <div className="stack">
                <Panel title="Orders by hour">
                  <div className="panel__body">
                    {d.by_hour.length === 0 ? <p className="muted small">No paid bills yet today.</p> : <Bars values={d.by_hour.map((h) => h.bills)} labels={d.by_hour.map((h) => h.key.slice(0, 2))} label="Paid bills per hour today" />}
                  </div>
                </Panel>
                <Panel title="Needs attention">
                  <ul className="ticket__lines">
                    {d.low_stock > 0 && <li><span className="ticket__qty person">{d.low_stock}</span><span>Ingredients at or below their low level. <Link to="/inventory">Stock</Link></span></li>}
                    {d.open_requests > 0 && <li><span className="ticket__qty person">{d.open_requests}</span><span>Guest requests waiting. <Link to="/floor">Floor</Link></span></li>}
                    {d.campaigns_to_approve > 0 && <li><span className="ticket__qty instrument">{d.campaigns_to_approve}</span><span>Campaign proposals waiting for approval. <Link to="/campaigns">Review</Link></span></li>}
                    {d.low_stock + d.open_requests + d.campaigns_to_approve === 0 && <li><span aria-hidden="true" /><span>All clear. Nothing needs you right now.</span></li>}
                  </ul>
                </Panel>
                {d.top_items.length > 0 && (
                  <Panel title="Top dishes today">
                    <table className="table"><tbody>{d.top_items.map((i) => <tr key={i.item}><td>{i.item}</td><td className="num">{i.quantity}</td><td className="num">{rupees(i.revenue)}</td></tr>)}</tbody></table>
                  </Panel>
                )}
                <Chip>{d.day}</Chip>
              </div>
            </div>
          </div>
        )}
      </Async>
    </>
  );
}
