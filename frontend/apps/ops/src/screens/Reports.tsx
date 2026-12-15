import { menu, rupees, todaySummary as t } from "@rms/data";
import { PageHead, Panel, Bars, Button, Segmented } from "@rms/ui";
import { useState } from "react";

export function Reports() {
  const [range, setRange] = useState<"7" | "30" | "90">("7");
  const top = menu.slice(0, 6).map((m, i) => ({ name: m.name, qty: [412, 388, 301, 265, 240, 198][i], sales: m.price * [412, 388, 301, 265, 240, 198][i] }));
  return (
    <>
      <PageHead title="Reports" sub="Sales, items, hours, staff, stock and campaigns. Export any table." actions={<><Segmented label="Range" value={range} onChange={setRange} options={[{ value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }]} /><Button>Export CSV</Button></>} />
      <div className="grid grid--2">
        <Panel title="Sales by day" meta={`last ${range} days`}>
          <div className="panel__body"><Bars values={[61, 58, 44, 72, 96, 118, 104].slice(0, 7)} labels={["Wed", "Thu", "Fri", "Sat", "Sun", "Mon", "Tue"]} label="Sales per day in thousands of rupees" /></div>
        </Panel>
        <Panel title="Orders by hour" meta="today">
          <div className="panel__body"><Bars values={t.hourly} labels={["12", "14", "16", "18", "19", "20", "21"]} label="Orders per hour" /></div>
        </Panel>
        <Panel title="Top dishes" meta={`last ${range} days`}>
          <table className="table">
            <thead><tr><th>Dish</th><th className="num">Sold</th><th className="num">Sales</th></tr></thead>
            <tbody>{top.map((r) => <tr key={r.name}><td>{r.name}</td><td className="num">{r.qty}</td><td className="num">{rupees(r.sales)}</td></tr>)}</tbody>
          </table>
        </Panel>
        <Panel title="Payment mix" meta={`last ${range} days`}>
          <table className="table">
            <thead><tr><th>Method</th><th className="num">Share</th><th className="num">Amount</th></tr></thead>
            <tbody>
              <tr><td>UPI</td><td className="num">54%</td><td className="num">{rupees(31400000)}</td></tr>
              <tr><td>Card</td><td className="num">28%</td><td className="num">{rupees(16300000)}</td></tr>
              <tr><td>Cash</td><td className="num">14%</td><td className="num">{rupees(8100000)}</td></tr>
              <tr><td>Wallet and points</td><td className="num">4%</td><td className="num">{rupees(2300000)}</td></tr>
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
