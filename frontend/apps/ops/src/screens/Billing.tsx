import { useState } from "react";
import { rupees, minutesSince } from "@rms/api";
import { Async, PageHead, Panel, Button, Segmented, Field, Chip, Notice } from "@rms/ui";
import { $api, download, errorMessage, refresh } from "../api";

type Method = "cash" | "card" | "upi" | "other";

function BillDetail({ id }: { id: string }) {
  const bill = $api.useQuery("get", "/api/v1/bills/{bill_id}", { params: { path: { bill_id: id } } });
  const [method, setMethod] = useState<Method>("upi");
  const [message, setMessage] = useState("");
  const [ok, setOk] = useState("");
  const done = (text = "") => ({
    onSuccess: () => { setMessage(""); setOk(text); refresh("/bills", "/floor", "/reports"); },
    onError: (e: unknown) => { setOk(""); setMessage(errorMessage(e)); },
  });
  const path = { params: { path: { bill_id: id } } };
  const issue = $api.useMutation("post", "/api/v1/bills/{bill_id}/issue", done("Bill issued."));
  const pay = $api.useMutation("post", "/api/v1/bills/{bill_id}/payments", done("Payment recorded."));
  const phone = $api.useMutation("put", "/api/v1/bills/{bill_id}/customer", done("Guest added."));
  const discount = $api.useMutation("post", "/api/v1/bills/{bill_id}/discounts", done("Discount added."));
  const offer = $api.useMutation("post", "/api/v1/bills/{bill_id}/offer", done("Offer applied."));
  const print = $api.useMutation("post", "/api/v1/bills/{bill_id}/print", done("Sent to the printer."));
  const voidBill = $api.useMutation("post", "/api/v1/bills/{bill_id}/void", done("Bill voided."));
  const refund = $api.useMutation("post", "/api/v1/bills/{bill_id}/payments/{payment_id}/refund", done("Refunded."));
  const field = (e: React.FormEvent<HTMLFormElement>, name: string) => String(new FormData(e.currentTarget).get(name) ?? "").trim();

  return (
    <Async query={bill}>
      {(b) => (
        <div className="grid grid--side">
          <Panel title={`Bill, table ${b.table_number ?? "?"}`} meta={<span className="measured">{b.invoice_number ?? "not issued"}</span>}>
            <table className="table">
              <thead><tr><th>Item</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th></tr></thead>
              <tbody>
                {b.items.filter((i) => !i.voided).map((i) => <tr key={i.id}><td>{i.name}</td><td className="num">{i.quantity}</td><td className="num">{rupees(i.unit_price)}</td><td className="num">{rupees(i.gross)}</td></tr>)}
                {b.discounts.map((d) => <tr key={d.id} className="row--plus"><td colSpan={3}>{d.reason}</td><td className="num">&minus;{rupees(d.amount)}</td></tr>)}
                {b.service_charge > 0 && <tr><td colSpan={3} className="muted">Service charge</td><td className="num">{rupees(b.service_charge)}</td></tr>}
                <tr><td colSpan={3} className="muted">CGST</td><td className="num">{rupees(b.cgst)}</td></tr>
                <tr><td colSpan={3} className="muted">SGST</td><td className="num">{rupees(b.sgst)}</td></tr>
                {b.round_off !== 0 && <tr><td colSpan={3} className="muted">Round off</td><td className="num">{rupees(b.round_off)}</td></tr>}
                <tr><td colSpan={3}><strong>Total</strong></td><td className="num"><strong>{rupees(b.total)}</strong></td></tr>
                {b.paid > 0 && <tr><td colSpan={3} className="muted">Paid</td><td className="num">{rupees(b.paid)}</td></tr>}
              </tbody>
            </table>
          </Panel>
          <div className="stack">
            <Panel title="Settle" actions={<Chip tone={b.status === "paid" ? "ok" : b.status === "issued" ? "cool" : "amber"}>{b.status}</Chip>}>
              <div className="panel__body stack">
                <div className="reading">{rupees(b.balance)}</div>
                <Notice>{message}</Notice>
                <Notice tone="ok">{ok}</Notice>
                {b.status === "open" && <Button variant="primary" block disabled={issue.isPending} onClick={() => issue.mutate(path)}>Issue the bill</Button>}
                {b.status === "issued" && (
                  <>
                    <Segmented label="Payment method" value={method} onChange={setMethod} options={[{ value: "upi", label: "UPI" }, { value: "card", label: "Card" }, { value: "cash", label: "Cash" }, { value: "other", label: "Other" }]} />
                    <Button variant="primary" size="lg" block disabled={pay.isPending} onClick={() => pay.mutate({ ...path, body: { method, amount: b.balance, tip: 0 } })}>Mark paid</Button>
                  </>
                )}
                {b.status === "paid" && b.payments.filter((x) => x.status === "paid" && x.amount - x.refunded > 0).map((x) => (
                  <Button key={x.id} size="sm" onClick={() => { const r = window.prompt("Reason for the refund?")?.trim(); if (r) refund.mutate({ params: { path: { bill_id: id, payment_id: x.id } }, body: { amount: x.amount - x.refunded, reason: r } }); }}>Refund {rupees(x.amount - x.refunded)} ({x.method})</Button>
                ))}
                {(b.status === "open" || b.status === "issued") && <Button size="sm" variant="ghost" onClick={() => { const r = window.prompt("Why is this bill being voided? Nothing is charged.")?.trim(); if (r) voidBill.mutate({ ...path, body: { reason: r } }); }}>Void bill</Button>}
                <div className="row">
                  <Button size="sm" onClick={() => print.mutate(path)}>Print</Button>
                  {b.status === "paid" && <Button size="sm" onClick={() => void download(`/api/v1/bills/${id}/invoice.pdf`, `${b.invoice_number ?? "invoice"}.pdf`.replace("/", "-"))}>Invoice PDF</Button>}
                </div>
              </div>
            </Panel>
            {b.status === "open" && (
              <Panel title="Guest and offers">
                <div className="panel__body stack" style={{ gap: "var(--space-xs)" }}>
                  <form className="stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => { e.preventDefault(); phone.mutate({ ...path, body: { phone: field(e, "phone"), name: field(e, "name") || null, whatsapp_opt_in: new FormData(e.currentTarget).get("optin") === "on" } }); }}>
                    <Field label="Guest phone" name="phone" type="tel" inputMode="tel" placeholder="+91" help="For the e-bill and loyalty points. Ask first." />
                    <Field label="Name" name="name" />
                    <label className="small"><input type="checkbox" name="optin" /> Guest agrees to WhatsApp offers</label>
                    <Button type="submit" size="sm">{b.customer_id ? "Update guest" : "Add guest"}</Button>
                  </form>
                  <form className="row" onSubmit={(e) => { e.preventDefault(); offer.mutate({ ...path, body: { code: field(e, "code") } }); }}>
                    <Field label="Offer code" name="code" />
                    <Button type="submit" size="sm">Apply</Button>
                  </form>
                  <form className="row" onSubmit={(e) => { e.preventDefault(); discount.mutate({ ...path, body: { mode: "percent", value: Math.round(Number(field(e, "pct")) * 100), reason: field(e, "why") || "Manager discount" } }); }}>
                    <Field label="Discount %" name="pct" type="number" min={1} max={100} />
                    <Field label="Reason" name="why" />
                    <Button type="submit" size="sm">Add</Button>
                  </form>
                </div>
              </Panel>
            )}
          </div>
        </div>
      )}
    </Async>
  );
}

function DayClose() {
  const summary = $api.useQuery("get", "/api/v1/billing/day-summary", {});
  const [message, setMessage] = useState("");
  const close = $api.useMutation("post", "/api/v1/billing/day-close", { onSuccess: () => { setMessage(""); refresh("/billing", "/reports"); }, onError: (e) => setMessage(errorMessage(e)) });
  return (
    <Panel title="Close the day" meta="Count the cash drawer, then close. Reports and the owner summary use this.">
      <Async query={summary}>
        {(d) => (
          <div className="panel__body stack" style={{ gap: "var(--space-xs)" }}>
            <div className="readings">
              <div><span className="muted small">Bills paid</span><div className="measured">{d.bills_paid}</div></div>
              <div><span className="muted small">Gross</span><div className="measured">{rupees(d.gross)}</div></div>
              <div><span className="muted small">Cash expected</span><div className="measured">{rupees(d.expected_cash)}</div></div>
            </div>
            {d.open_sessions > 0 && <p className="small muted">{d.open_sessions} tables are still open and {d.unsettled_bills} bills are unsettled.</p>}
            {d.closed ? <Chip tone="ok">Closed{d.variance !== null && d.variance !== undefined ? `, cash difference ${rupees(d.variance)}` : ""}</Chip> : (
              <form className="row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); close.mutate({ body: { counted_cash: Math.round(Number(f.get("cash")) * 100), force: f.get("force") === "on", note: String(f.get("note") ?? "") || null } }); }}>
                <Field label="Cash counted in rupees" name="cash" type="number" min={0} step="0.01" required />
                <Field label="Note" name="note" />
                <label className="small"><input type="checkbox" name="force" /> Close even with open tables</label>
                <Button type="submit" variant="primary" disabled={close.isPending}>Close day</Button>
              </form>
            )}
            <Notice>{message}</Notice>
          </div>
        )}
      </Async>
    </Panel>
  );
}

export function Billing() {
  const bills = $api.useQuery("get", "/api/v1/bills", { params: { query: { limit: 60 } } });
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <>
      <PageHead title="Billing" sub="Open and issued bills. Pick one to settle." />
      <Async query={bills}>
        {(list) => {
          const waiting = list.filter((b) => b.status === "open" || b.status === "issued");
          const id = picked ?? waiting[0]?.id;
          if (waiting.length === 0) return <div className="stack"><p className="muted">No bills waiting. They appear when a table asks for the bill or is billed from the floor.</p><DayClose /></div>;
          return (
            <div className="stack">
              <div className="cats" role="group" aria-label="Bills">
                {waiting.map((b) => <button key={b.id} type="button" aria-pressed={id === b.id} onClick={() => setPicked(b.id)}>Table {b.table_number ?? "?"}, {rupees(b.total)} <span className="muted xs">{minutesSince(b.created_at)} min</span></button>)}
              </div>
              {id && <BillDetail id={id} key={id} />}
              <DayClose />
            </div>
          );
        }}
      </Async>
    </>
  );
}
