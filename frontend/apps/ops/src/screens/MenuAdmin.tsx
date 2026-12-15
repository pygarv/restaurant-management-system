import { useState } from "react";
import { rupees } from "@rms/api";
import { Async, PageHead, Panel, Button, Tabs, Chip, Field, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

export function MenuAdmin() {
  const menu = $api.useQuery("get", "/api/v1/menu", { params: { query: { include_inactive: true } } });
  const [cat, setCat] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [message, setMessage] = useState("");
  const done = { onSuccess: () => { setMessage(""); refresh("/menu"); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
  const availability = $api.useMutation("put", "/api/v1/menu/items/{item_id}/availability", done);
  const create = $api.useMutation("post", "/api/v1/menu/items", { ...done, onSuccess: () => { setAdding(false); done.onSuccess(); } });
  const count = menu.data?.reduce((n, c) => n + c.items.length, 0) ?? 0;

  return (
    <>
      <PageHead title="Menu" sub={`${count} dishes. Changes reach guest phones in seconds.`} actions={<Button variant="primary" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add dish"}</Button>} />
      <Notice>{message}</Notice>
      <Async query={menu} isEmpty={(m) => m.length === 0} emptyTitle="No menu yet">
        {(categories) => {
          const active = cat ?? categories[0]?.id;
          const current = categories.find((c) => c.id === active);
          return (
            <div className="stack">
              {adding && (
                <Panel title="New dish">
                  <form className="panel__body stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); create.mutate({ body: { category_id: String(f.get("category")), name: String(f.get("name")), price: Math.round(Number(f.get("price")) * 100), veg: f.get("veg") === "on" } }); }}>
                    <Field label="Name" name="name" required />
                    <Field label="Price in rupees" name="price" type="number" min={0} step="0.01" required />
                    <label className="small">Category <select name="category" className="input" defaultValue={active}>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
                    <label className="small"><input type="checkbox" name="veg" defaultChecked /> Vegetarian</label>
                    <Button type="submit" variant="primary" disabled={create.isPending}>Save dish</Button>
                  </form>
                </Panel>
              )}
              <Panel>
                <Tabs label="Category" value={active ?? ""} onChange={setCat} tabs={categories.map((c) => ({ value: c.id, label: c.name }))} />
                <table className="table">
                  <thead><tr><th>Dish</th><th>Tags</th><th className="num">Price</th><th>Available</th></tr></thead>
                  <tbody>
                    {current?.items.map((m) => (
                      <tr key={m.id}>
                        <td><span className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} role="img" aria-label={m.veg ? "Veg" : "Non-veg"} />{m.name}</span><span className="muted xs">{m.description}</span></td>
                        <td className="row">{m.tags.map((t) => <Chip key={t}>{t}</Chip>)}{m.stock_blocked && <Chip tone="bad">Out of stock</Chip>}</td>
                        <td className="num">{m.variants.length > 0 ? m.variants.map((v) => rupees(v.price)).join(" / ") : rupees(m.price)}</td>
                        <td><Button size="sm" aria-pressed={m.available} onClick={() => availability.mutate({ params: { path: { item_id: m.id } }, body: { available: !m.available } })}>{m.available ? "On" : "Sold out"}</Button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
            </div>
          );
        }}
      </Async>
    </>
  );
}
