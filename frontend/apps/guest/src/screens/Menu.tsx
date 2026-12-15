import { useState } from "react";
import { Search } from "lucide-react";
import { categories, menu, rupees } from "@rms/data";
import { LinkButton } from "@rms/ui";
import { useSession } from "../session";

export function Menu() {
  const { cart, setQty, cartTotal } = useSession();
  const [cat, setCat] = useState<string>("All");
  const [veg, setVeg] = useState(false);
  const [q, setQ] = useState("");
  const items = menu.filter((m) => (cat === "All" || m.category === cat) && (!veg || m.veg) && m.name.toLowerCase().includes(q.toLowerCase()));
  const count = cart.reduce((n, l) => n + l.qty, 0);

  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-sm)" }}>
        <div className="search">
          <Search aria-hidden="true" />
          <input className="input" type="search" name="q" placeholder="Search dishes" aria-label="Search dishes" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="cats" role="group" aria-label="Categories">
          <button type="button" aria-pressed={veg} onClick={() => setVeg(!veg)}>Veg only</button>
          {["All", ...categories].map((c) => (
            <button key={c} type="button" aria-pressed={cat === c} onClick={() => setCat(c)}>{c}</button>
          ))}
        </div>
      </div>

      <section aria-label="Dishes">
        {items.length === 0 && <p className="muted">Nothing matches. Try another word or clear the filters.</p>}
        {items.map((m) => {
          const qty = cart.find((l) => l.itemId === m.id)?.qty ?? 0;
          return (
            <article key={m.id} className={`dish${m.available ? "" : " dish--out"}`}>
              <div>
                <div className="dish__name">
                  <span className={`veg${m.veg ? "" : " veg--no"}`} role="img" aria-label={m.veg ? "Vegetarian" : "Non-vegetarian"} />
                  {m.name}
                </div>
                {m.description && <p className="dish__desc">{m.description}</p>}
                <div className="dish__price">{m.available ? rupees(m.price) : "Sold out"}</div>
              </div>
              {m.available && (qty === 0 ? (
                <button type="button" className="btn btn--sm" onClick={() => setQty(m.id, 1)} aria-label={`Add ${m.name}`}>Add</button>
              ) : (
                <div className="stepper" role="group" aria-label={`${m.name} quantity`}>
                  <button type="button" onClick={() => setQty(m.id, qty - 1)} aria-label="Remove one">&minus;</button>
                  <output aria-live="polite">{qty}</output>
                  <button type="button" onClick={() => setQty(m.id, qty + 1)} aria-label="Add one">+</button>
                </div>
              ))}
            </article>
          );
        })}
      </section>

      {count > 0 && (
        <div className="guest__cta">
          <LinkButton to="/cart" variant="primary" size="lg" block>
            <span>Review order</span>
            <span className="measured">{count} items, {rupees(cartTotal)}</span>
          </LinkButton>
        </div>
      )}
    </main>
  );
}
