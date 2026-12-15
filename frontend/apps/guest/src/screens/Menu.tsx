import { useState } from "react";
import { Search } from "lucide-react";
import { rupees } from "@rms/api";
import { Async, Button, LinkButton } from "@rms/ui";
import { $api } from "../api";
import { useCart } from "../cart";

type Item = NonNullable<ReturnType<typeof useMenu>["data"]>[number]["items"][number];
const useMenu = () => $api.useQuery("get", "/api/v1/guest/menu");

function Options({ item, onDone }: { item: Item; onDone: () => void }) {
  const cart = useCart();
  const [variant, setVariant] = useState(item.variants.find((v) => v.is_default)?.id ?? item.variants[0]?.id);
  const [chosen, setChosen] = useState<string[]>([]);
  const groups = item.modifier_groups ?? [];
  const toggle = (groupIds: string[], max: number, id: string) =>
    setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c.filter((x) => max > 1 || !groupIds.includes(x)), id]));
  const missing = groups.find((g) => chosen.filter((id) => g.options.some((o) => o.id === id)).length < g.min_select);
  const v = item.variants.find((x) => x.id === variant);
  const delta = groups.flatMap((g) => g.options).filter((o) => chosen.includes(o.id)).reduce((s, o) => s + o.price_delta, 0);
  const price = (v ? (v.effective_price ?? v.price) : item.effective_price) + delta;
  return (
    <div className="stack panel__body" style={{ gap: "var(--space-xs)" }}>
      {item.variants.length > 0 && (
        <div className="choice" role="radiogroup" aria-label="Size">
          {item.variants.map((x) => <button key={x.id} type="button" aria-pressed={variant === x.id} onClick={() => setVariant(x.id)}>{x.name} {rupees(x.effective_price ?? x.price)}</button>)}
        </div>
      )}
      {groups.map((g) => (
        <fieldset key={g.id} className="stack" style={{ border: 0, padding: 0, gap: "var(--space-2xs)" }}>
          <legend className="small muted">{g.name}{g.min_select > 0 ? " (required)" : ""}</legend>
          {g.options.filter((o) => o.available !== false).map((o) => (
            <label key={o.id} className="small"><input type={g.max_select > 1 ? "checkbox" : "radio"} name={g.id} checked={chosen.includes(o.id)} onChange={() => toggle(g.options.map((x) => x.id), g.max_select, o.id)} /> {o.name}{o.price_delta ? ` +${rupees(o.price_delta)}` : ""}</label>
          ))}
        </fieldset>
      ))}
      <Button variant="primary" disabled={Boolean(missing)} onClick={() => { cart.add({ itemId: item.id, variantId: variant, optionIds: chosen, name: v ? `${item.name} (${v.name})` : item.name, unitPrice: price }); onDone(); }}>Add, {rupees(price)}</Button>
    </div>
  );
}

export function Menu() {
  const menu = useMenu();
  const cart = useCart();
  const [cat, setCat] = useState("all");
  const [veg, setVeg] = useState(false);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  return (
    <main className="guest__main">
      <Async query={menu} isEmpty={(m) => m.length === 0} emptyTitle="The menu is not ready yet" emptyBody="Please ask your waiter.">
        {(categories) => {
          const items = categories.filter((c) => cat === "all" || c.id === cat).flatMap((c) => c.items).filter((m) => (!veg || m.veg) && m.name.toLowerCase().includes(q.toLowerCase()));
          return (
            <>
              <div className="stack" style={{ gap: "var(--space-sm)" }}>
                <div className="search">
                  <Search aria-hidden="true" />
                  <input className="input" type="search" name="q" placeholder="Search dishes" aria-label="Search dishes" value={q} onChange={(e) => setQ(e.target.value)} />
                </div>
                <div className="cats" role="group" aria-label="Categories">
                  <button type="button" aria-pressed={veg} onClick={() => setVeg(!veg)}>Veg only</button>
                  <button type="button" aria-pressed={cat === "all"} onClick={() => setCat("all")}>All</button>
                  {categories.map((c) => <button key={c.id} type="button" aria-pressed={cat === c.id} onClick={() => setCat(c.id)}>{c.name}</button>)}
                </div>
              </div>
              <section aria-label="Dishes">
                {items.length === 0 && <p className="muted">Nothing matches. Try another word or clear the filters.</p>}
                {items.map((m) => {
                  const simple = m.variants.length === 0 && (m.modifier_groups ?? []).length === 0;
                  const from = m.variants.length > 0 ? Math.min(...m.variants.map((v) => v.effective_price ?? v.price)) : m.effective_price;
                  return (
                    <article key={m.id} className={`dish${m.orderable ? "" : " dish--out"}`}>
                      <div>
                        <div className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} role="img" aria-label={m.veg ? "Vegetarian" : "Non-vegetarian"} />{m.name}</div>
                        {m.description && <p className="dish__desc">{m.description}</p>}
                        <div className="dish__price">{m.orderable ? `${m.variants.length > 0 ? "From " : ""}${rupees(from)}` : m.unavailable_reason ?? "Sold out"}</div>
                        {open === m.id && <Options item={m} onDone={() => setOpen(null)} />}
                      </div>
                      {m.orderable && (
                        <button type="button" className="btn btn--sm" aria-label={`Add ${m.name}`} onClick={() => (simple ? cart.add({ itemId: m.id, optionIds: [], name: m.name, unitPrice: m.effective_price }) : setOpen(open === m.id ? null : m.id))}>{simple ? "Add" : open === m.id ? "Close" : "Choose"}</button>
                      )}
                    </article>
                  );
                })}
              </section>
            </>
          );
        }}
      </Async>
      {cart.count > 0 && (
        <div className="guest__cta">
          <LinkButton to="/cart" variant="primary" size="lg" block><span>Review order</span><span className="measured">{cart.count} items, {rupees(cart.total)}</span></LinkButton>
        </div>
      )}
    </main>
  );
}
