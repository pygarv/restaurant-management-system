import { Link } from "react-router-dom";
import { orders, itemById, rupees, todaySummary as t, ingredients } from "@rms/data";
import { PageHead, Panel, Stat, Chip, Bars, LinkButton } from "@rms/ui";

export function Dashboard() {
  const live = orders.filter((o) => o.status !== "served");
  const low = ingredients.filter((i) => i.stock < i.reorderAt);
  return (
    <>
      <PageHead title="Today" sub={<>Tuesday 16 December. Service since <span className="measured instrument">12:00</span>.</>} actions={<LinkButton to="/kitchen">Open kitchen screen</LinkButton>} />
      <div className="stack">
        <div className="readings">
          <Stat label="Sales, paid" value={rupees(t.sales)} />
          <Stat label="Orders" value={t.orders} />
          <Stat label="Covers" value={t.covers} />
          <Stat label="Tables busy" value={`${t.occupancy} of ${t.tablesTotal}`} />
          <Stat label="Order to ready" value={t.avgPrepMinutes.toFixed(1)} unit="min" />
          <Stat label="Rating, 7 days" value={t.rating.toFixed(1)} unit="of 5" />
        </div>
        <div className="grid grid--side">
          <Panel title="Live orders" meta={`${live.length} open`} actions={<Link to="/floor" className="small">Floor</Link>}>
            <table className="table">
              <thead><tr><th>Table</th><th>Items</th><th>Status</th><th className="num">Minutes</th></tr></thead>
              <tbody>
                {live.map((o) => (
                  <tr key={o.id}>
                    <td className="measured">{o.table}</td>
                    <td>{o.lines.map((l) => `${l.qty} ${itemById(l.itemId).name}`).join(", ")}</td>
                    <td><Chip tone={o.status === "ready" ? "ok" : o.status === "preparing" ? "cool" : "amber"}>{o.status}</Chip></td>
                    <td className={`num${o.minutesAgo > 15 ? " person" : ""}`}>{o.minutesAgo}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
          <div className="stack">
            <Panel title="Orders by hour">
              <div className="panel__body"><Bars values={t.hourly} labels={["12", "14", "16", "18", "19", "20", "21"]} label="Orders per hour today" /></div>
            </Panel>
            <Panel title="Needs attention">
              <ul className="ticket__lines">
                {low.map((i) => <li key={i.id}><span className="ticket__qty person">{i.stock}</span><span>{i.name} below reorder level of {i.reorderAt} {i.unit}. <Link to="/inventory">Stock</Link></span></li>)}
                <li><span className="ticket__qty person">3</span><span>Waiter call open for 3 min at table 4.</span></li>
                <li><span className="ticket__qty instrument">2</span><span>Campaign proposals waiting for approval. <Link to="/campaigns">Review</Link></span></li>
              </ul>
            </Panel>
          </div>
        </div>
      </div>
    </>
  );
}
