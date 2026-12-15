import { customers, rupees } from "@rms/data";
import { PageHead, Panel, Chip, Stat, Button } from "@rms/ui";

export function Customers() {
  const consented = customers.filter((c) => c.consent).length;
  return (
    <>
      <PageHead title="Customers" sub="Captured at billing. Phone numbers stay masked below manager." actions={<Button>Export consented list</Button>} />
      <div className="stack">
        <div className="readings">
          <Stat label="Profiles" value="1,412" />
          <Stat label="With consent" value={`${Math.round((consented / customers.length) * 100)}%`} />
          <Stat label="Returned in 30 days" value="38%" />
          <Stat label="Average bill" value={rupees(186000)} />
        </div>
        <Panel title="Recent" meta="Sorted by last visit">
          <table className="table">
            <thead><tr><th>Name</th><th>Phone</th><th className="num">Visits</th><th>Last visit</th><th className="num">Spend</th><th>Usually orders</th><th>Tier</th><th>WhatsApp</th></tr></thead>
            <tbody>
              {customers.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td><td className="measured muted">{c.phone}</td><td className="num">{c.visits}</td>
                  <td className="measured instrument">{c.lastVisit}</td><td className="num">{rupees(c.spend)}</td><td className="muted">{c.favourite}</td>
                  <td><Chip tone={c.tier === "Gold" ? "amber" : c.tier === "Silver" ? "cool" : "neutral"}>{c.tier}</Chip></td>
                  <td>{c.consent ? <Chip tone="ok">Opted in</Chip> : <Chip>No consent</Chip>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
