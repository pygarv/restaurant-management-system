import { useState } from "react";
import { Link } from "react-router-dom";
import { CreditCard, HandCoins, Wallet } from "lucide-react";
import { itemById, rupees } from "@rms/data";
import { Button, Field } from "@rms/ui";
import { useSession } from "../session";

export function Bill() {
  const { placed, table } = useSession();
  const [method, setMethod] = useState<"online" | "counter" | "wallet">("online");
  const [phone, setPhone] = useState("");
  const [consent, setConsent] = useState(true);
  const lines = placed.flatMap((o) => o.lines);
  const items = lines.reduce((s, l) => s + itemById(l.itemId).price * l.qty, 0);
  const gst = Math.round(items * 0.05);
  const total = items + gst;

  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>Your bill</h1>
        <p className="muted">Table {table}. Pay online now, or at the counter on your way out.</p>
      </div>

      <section className="panel" aria-label="Bill">
        <div className="panel__body">
          {lines.length === 0 && <p className="muted small">Nothing has been ordered at this table yet.</p>}
          {lines.map((l, i) => (
            <div key={i} className="bill-line"><span><span className="measured">{l.qty}</span> {itemById(l.itemId).name}</span><span className="measured">{rupees(itemById(l.itemId).price * l.qty)}</span></div>
          ))}
          <div className="bill-line"><span>GST 5%</span><span className="measured">{rupees(gst)}</span></div>
          <div className="bill-line bill-line--total"><span>Total</span><span className="measured">{rupees(total)}</span></div>
        </div>
      </section>

      <section className="stack" aria-label="How to pay" style={{ gap: "var(--space-xs)" }}>
        <h2>How would you like to pay?</h2>
        <div className="choice">
          <button type="button" aria-pressed={method === "online"} onClick={() => setMethod("online")}><CreditCard aria-hidden="true" />UPI or card</button>
          <button type="button" aria-pressed={method === "wallet"} onClick={() => setMethod("wallet")}><Wallet aria-hidden="true" />Wallet, {rupees(120000)}</button>
          <button type="button" aria-pressed={method === "counter"} onClick={() => setMethod("counter")}><HandCoins aria-hidden="true" />At the counter</button>
        </div>
      </section>

      <form className="stack" data-endpoint="" onSubmit={(e) => e.preventDefault()} aria-label="Rewards">
        <Field label="Phone number for rewards" type="tel" inputMode="tel" autoComplete="tel" name="phone" placeholder="+91" value={phone} onChange={(e) => setPhone(e.target.value)} help={phone ? "You earn 1 point per rupee on this bill." : "Optional. Earns points and sends the e-bill on WhatsApp."} />
        <label className="consent small ink2">
          <input type="checkbox" name="consent" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          Send me offers on WhatsApp. Reply STOP any time.
        </label>
        <div className="guest__cta">
          <Button type="submit" variant="primary" size="lg" block disabled={lines.length === 0}>
            {method === "counter" ? "Ask for the bill" : `Pay ${rupees(total)}`}
          </Button>
        </div>
      </form>
      <p className="small muted">Payment opens in the gateway chosen by the restaurant. Nothing is charged in this prototype. <Link to="/feedback">Skip to feedback</Link></p>
    </main>
  );
}
