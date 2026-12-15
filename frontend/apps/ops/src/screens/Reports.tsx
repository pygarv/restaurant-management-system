import { useState } from "react";
import { rupees } from "@rms/api";
import { Async, PageHead, Panel, Bars, Button, Segmented, Notice } from "@rms/ui";
import { download, errorMessage, useLoose } from "../api";

interface Sale { key: string; bills: number; sales: number; avg_bill: number }
interface ItemRow { item: string; quantity: number; revenue: number }
interface Pay { method: string; payments: number; amount: number; refunded: number; net: number }
interface Waiter { waiter: string; orders: number; sales: number }

const days = (n: number) => new Date(Date.now() - (n - 1) * 86400000).toISOString().slice(0, 10);

export function Reports() {
  const [range, setRange] = useState<"7" | "30" | "90">("7");
  const [message, setMessage] = useState("");
  const q = { from: days(Number(range)), to: new Date().toISOString().slice(0, 10) };
  const sales = useLoose<Sale[]>("/api/v1/reports/sales", { ...q, group: "day" });
  const hours = useLoose<Sale[]>("/api/v1/reports/sales", { ...q, group: "hour" });
  const items = useLoose<ItemRow[]>("/api/v1/reports/items", q);
  const pays = useLoose<Pay[]>("/api/v1/reports/payments", q);
  const waiters = useLoose<Waiter[]>("/api/v1/reports/waiters", q);
  const exportCsv = async (report: string) => {
    try {
      await download(`/api/v1/reports/${report}?from=${q.from}&to=${q.to}&format=csv`, `${report}-${q.from}-to-${q.to}.csv`);
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };
  const total = pays.data?.reduce((s, p) => s + p.net, 0) ?? 0;
  return (
    <>
      <PageHead title="Reports" sub="Business days in the outlet's time zone. Export any table as CSV." actions={<><Segmented label="Range" value={range} onChange={setRange} options={[{ value: "7", label: "7 days" }, { value: "30", label: "30 days" }, { value: "90", label: "90 days" }]} /></>} />
      <Notice>{message}</Notice>
      <div className="grid grid--2">
        <Panel title="Sales by day" actions={<Button size="sm" onClick={() => void exportCsv("sales")}>CSV</Button>}>
          <Async query={sales} isEmpty={(s) => s.length === 0} emptyTitle="No paid bills in this range">
            {(rows) => <div className="panel__body"><Bars values={rows.map((r) => Math.round(r.sales / 100))} labels={rows.map((r) => r.key.slice(5))} label="Sales per day in rupees" /></div>}
          </Async>
        </Panel>
        <Panel title="Bills by hour">
          <Async query={hours} isEmpty={(s) => s.length === 0} emptyTitle="No paid bills in this range">
            {(rows) => <div className="panel__body"><Bars values={rows.map((r) => r.bills)} labels={rows.map((r) => r.key.slice(0, 2))} label="Bills per hour" /></div>}
          </Async>
        </Panel>
        <Panel title="Top dishes" actions={<Button size="sm" onClick={() => void exportCsv("items")}>CSV</Button>}>
          <Async query={items} isEmpty={(s) => s.length === 0} emptyTitle="Nothing sold in this range">
            {(rows) => (
              <table className="table">
                <thead><tr><th>Dish</th><th className="num">Sold</th><th className="num">Sales</th></tr></thead>
                <tbody>{rows.slice(0, 10).map((r) => <tr key={r.item}><td>{r.item}</td><td className="num">{r.quantity}</td><td className="num">{rupees(r.revenue)}</td></tr>)}</tbody>
              </table>
            )}
          </Async>
        </Panel>
        <Panel title="Payment mix" actions={<Button size="sm" onClick={() => void exportCsv("payments")}>CSV</Button>}>
          <Async query={pays} isEmpty={(s) => s.length === 0} emptyTitle="No payments in this range">
            {(rows) => (
              <table className="table">
                <thead><tr><th>Method</th><th className="num">Share</th><th className="num">Net amount</th></tr></thead>
                <tbody>{rows.map((r) => <tr key={r.method}><td>{r.method}</td><td className="num">{total ? Math.round((r.net / total) * 100) : 0}%</td><td className="num">{rupees(r.net)}</td></tr>)}</tbody>
              </table>
            )}
          </Async>
        </Panel>
        <Panel title="Waiters" actions={<Button size="sm" onClick={() => void exportCsv("waiters")}>CSV</Button>}>
          <Async query={waiters} isEmpty={(s) => s.length === 0} emptyTitle="No orders in this range">
            {(rows) => (
              <table className="table">
                <thead><tr><th>Waiter</th><th className="num">Orders</th><th className="num">Sales</th></tr></thead>
                <tbody>{rows.map((r) => <tr key={r.waiter}><td>{r.waiter}</td><td className="num">{r.orders}</td><td className="num">{rupees(r.sales)}</td></tr>)}</tbody>
              </table>
            )}
          </Async>
        </Panel>
      </div>
    </>
  );
}
