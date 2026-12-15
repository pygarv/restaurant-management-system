import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { rupees } from "@rms/api";
import { Button, LinkButton, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";
import { useCart } from "../cart";

export function Cart() {
  const cart = useCart();
  const nav = useNavigate();
  const [message, setMessage] = useState("");
  const place = $api.useMutation("post", "/api/v1/guest/orders", {
    onSuccess: () => { cart.clear(); refresh("/guest/orders", "/guest/bill"); nav("/order"); },
    onError: (e) => setMessage(errorMessage(e)),
  });

  if (cart.lines.length === 0) {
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
        {cart.lines.map((l) => (
          <article key={l.key} className="dish">
            <div className="stack" style={{ gap: "var(--space-xs)" }}>
              <div className="dish__name">{l.name}</div>
              <div className="dish__price">{rupees(l.unitPrice * l.qty)}</div>
              <input className="input" type="text" name={`note-${l.key}`} placeholder="A note for the kitchen, like less spicy" aria-label={`Note for ${l.name}`} value={l.note ?? ""} onChange={(e) => cart.setNote(l.key, e.target.value)} />
            </div>
            <div className="stepper" role="group" aria-label={`${l.name} quantity`}>
              <button type="button" onClick={() => cart.setQty(l.key, l.qty - 1)} aria-label="Remove one">&minus;</button>
              <output>{l.qty}</output>
              <button type="button" onClick={() => cart.setQty(l.key, l.qty + 1)} aria-label="Add one">+</button>
            </div>
          </article>
        ))}
      </section>
      <section className="panel" aria-label="Totals">
        <div className="panel__body">
          <div className="bill-line bill-line--total"><span>Items</span><span className="measured">{rupees(cart.total)}</span></div>
          <p className="small muted">Taxes are added on the final bill.</p>
        </div>
      </section>
      <Notice>{message}</Notice>
      <div className="guest__cta">
        <Button variant="primary" size="lg" block disabled={place.isPending} onClick={() => place.mutate({ body: { items: cart.lines.map((l) => ({ item_id: l.itemId, variant_id: l.variantId ?? null, modifier_option_ids: l.optionIds, quantity: l.qty, note: l.note || null })) } })}>{place.isPending ? "Sending" : "Send to the kitchen"}</Button>
      </div>
    </main>
  );
}
