import { useState } from "react";
import { orders, itemById, rupees } from "@rms/data";
import { PageHead, Panel, Button, Segmented, Field, Chip } from "@rms/ui";

export function Billing() {
  const [method, setMethod] = useState<"upi" | "card" | "cash" | "wallet">("upi");
  const [split, setSplit] = useState<"one" | "equal" | "items">("one");
  const lines = orders.filter((o) => o.table === 3).flatMap((o) => o.lines);
  const items = lines.reduce((s, l) => s + itemById(l.itemId).price * l.qty, 0);
  const discount = 15000;
  const taxable = items - discount;
  const cgst = Math.round(taxable * 0.025);
  const total = taxable + cgst * 2;
  return (
    <>
      <PageHead title="Billing" sub="Table 3 asked for the bill 4 minutes ago." actions={<Segmented label="Split" value={split} onChange={setSplit} options={[{ value: "one", label: "One bill" }, { value: "equal", label: "Split equally" }, { value: "items", label: "By items" }]} />} />
      <div className="grid grid--side">
        <Panel title="Bill, table 3" meta={<span className="measured">INV 2025-26/0412</span>}>
          <table className="table">
            <thead><tr><th>Item</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th></tr></thead>
            <tbody>
              {lines.map((l, i) => { const m = itemById(l.itemId); return <tr key={i}><td>{m.name}</td><td className="num">{l.qty}</td><td className="num">{rupees(m.price)}</td><td className="num">{rupees(m.price * l.qty)}</td></tr>; })}
              <tr className="row--plus"><td colSpan={3}>Offer DIWALI15, approved by Kavita Rao</td><td className="num">&minus;{rupees(discount)}</td></tr>
              <tr><td colSpan={3} className="muted">CGST 2.5%</td><td className="num">{rupees(cgst)}</td></tr>
              <tr><td colSpan={3} className="muted">SGST 2.5%</td><td className="num">{rupees(cgst)}</td></tr>
              <tr><td colSpan={3}><strong>Total</strong></td><td className="num"><strong>{rupees(total)}</strong></td></tr>
            </tbody>
          </table>
        </Panel>
        <div className="stack">
          <Panel title="Settle">
            <div className="panel__body stack">
              <div className="reading">{rupees(total)}</div>
              <Segmented label="Payment method" value={method} onChange={setMethod} options={[{ value: "upi", label: "UPI" }, { value: "card", label: "Card" }, { value: "cash", label: "Cash" }, { value: "wallet", label: "Wallet" }]} />
              {method === "cash" && <Field label="Cash received" name="cash" inputMode="numeric" placeholder="0" help="Change is calculated for you." />}
              <Field label="Guest phone" name="phone" type="tel" inputMode="tel" placeholder="+91" help="For the e-bill and loyalty points. Ask before entering." />
              <Button variant="primary" size="lg" block>Mark paid and print</Button>
              <div className="row"><Button size="sm">Add discount</Button><Button size="sm">Redeem points</Button><Button size="sm" variant="danger">Void item</Button></div>
            </div>
          </Panel>
          <Panel title="Customer">
            <div className="panel__body stack" style={{ gap: "var(--space-xs)" }}>
              <div className="spread"><span>Anita Mehra</span><Chip tone="amber">Gold</Chip></div>
              <span className="small muted">14 visits, usually orders butter chicken. 2,640 points available, worth {rupees(264000)}.</span>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}
