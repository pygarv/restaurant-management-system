import { useNavigate } from "react-router-dom";
import { itemById, rupees } from "@rms/data";
import { Button, LinkButton } from "@rms/ui";
import { useSession } from "../session";

export function Cart() {
  const { cart, setQty, setNote, cartTotal, placeOrder } = useSession();
  const nav = useNavigate();
  const gst = Math.round(cartTotal * 0.05);

  if (cart.length === 0) {
    return (
      <main className="guest__main">
        <h1>Your order is empty</h1>
        <p className="muted">Add a few dishes from the menu and they will show up here.</p>
        <LinkButton to="/menu" variant="primary">Back to the menu</LinkButton>
      </main>
    );
  }

  return (
    <main className="guest__main">
      <h1>Review your order</h1>
      <section aria-label="Items">
        {cart.map((l) => {
          const m = itemById(l.itemId);
          return (
            <article key={l.itemId} className="dish">
              <div className="stack" style={{ gap: "var(--space-xs)" }}>
                <div className="dish__name">{m.name}</div>
                <div className="dish__price">{rupees(m.price * l.qty)}</div>
                <input className="input" type="text" name={`note-${l.itemId}`} placeholder="A note for the kitchen, like less spicy" aria-label={`Note for ${m.name}`} value={l.note ?? ""} onChange={(e) => setNote(l.itemId, e.target.value)} />
              </div>
              <div className="stepper" role="group" aria-label={`${m.name} quantity`}>
                <button type="button" onClick={() => setQty(l.itemId, l.qty - 1)} aria-label="Remove one">&minus;</button>
                <output>{l.qty}</output>
                <button type="button" onClick={() => setQty(l.itemId, l.qty + 1)} aria-label="Add one">+</button>
              </div>
            </article>
          );
        })}
      </section>
      <section className="panel" aria-label="Totals">
        <div className="panel__body">
          <div className="bill-line"><span>Items</span><span className="measured">{rupees(cartTotal)}</span></div>
          <div className="bill-line"><span>GST 5%</span><span className="measured">{rupees(gst)}</span></div>
          <div className="bill-line bill-line--total"><span>To pay</span><span className="measured">{rupees(cartTotal + gst)}</span></div>
        </div>
      </section>
      <div className="guest__cta">
        <Button variant="primary" size="lg" block onClick={() => nav(`/order/${placeOrder()}`)}>Send to the kitchen</Button>
      </div>
    </main>
  );
}
