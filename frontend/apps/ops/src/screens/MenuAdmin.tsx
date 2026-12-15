import { Fragment, useState } from "react";
import { rupees } from "@rms/api";
import { Async, PageHead, Panel, Button, Tabs, Chip, Field, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

type MenuItem = NonNullable<ReturnType<typeof useMenuData>["data"]>[number]["items"][number];
const useMenuData = () => $api.useQuery("get", "/api/v1/menu", { params: { query: { include_inactive: true } } });

function Recipe({ item, onError }: { item: MenuItem; onError: (m: string) => void }) {
  const recipe = $api.useQuery("get", "/api/v1/menu/items/{item_id}/recipe", { params: { path: { item_id: item.id } } });
  const ingredients = $api.useQuery("get", "/api/v1/ingredients");
  const save = $api.useMutation("put", "/api/v1/menu/items/{item_id}/recipe", { onSuccess: () => { onError(""); refresh("/menu"); }, onError: (e) => onError(errorMessage(e)) });
  const lines = (recipe.data?.lines ?? []).map((l) => ({ ingredient_id: l.ingredient_id, quantity: l.quantity, variant_id: l.variant_id }));
  const put = (next: typeof lines) => save.mutate({ params: { path: { item_id: item.id } }, body: { lines: next } }, { onSuccess: () => void recipe.refetch() });
  return (
    <div className="stack" style={{ gap: "var(--space-xs)" }}>
      <p className="small muted">What one portion uses. Stock goes down when the dish is served.{recipe.data ? ` Cost per portion ${rupees(Math.round(recipe.data.cost))}.` : ""}</p>
      {(recipe.data?.lines ?? []).map((l) => (
        <div key={`${l.ingredient_id}${l.variant_id}`} className="spread small"><span>{l.ingredient_name}, {l.quantity} {l.unit}</span><Button size="sm" variant="ghost" onClick={() => put(lines.filter((x) => x.ingredient_id !== l.ingredient_id || x.variant_id !== l.variant_id))}>Remove</Button></div>
      ))}
      <form className="row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); put([...lines, { ingredient_id: String(f.get("ingredient")), quantity: Number(f.get("qty")), variant_id: null }]); e.currentTarget.reset(); }}>
        <select name="ingredient" className="input" aria-label="Ingredient" required>{(ingredients.data ?? []).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.unit})</option>)}</select>
        <Field label="Quantity" name="qty" type="number" min={0} step="any" required />
        <Button type="submit">Add</Button>
      </form>
    </div>
  );
}

function DishEditor({ item, onDone, onError }: { item: MenuItem; onDone: () => void; onError: (m: string) => void }) {
  const stations = $api.useQuery("get", "/api/v1/stations");
  const groups = $api.useQuery("get", "/api/v1/modifier-groups");
  const save = $api.useMutation("patch", "/api/v1/menu/items/{item_id}", { onSuccess: () => { onError(""); refresh("/menu"); onDone(); }, onError: (e) => onError(errorMessage(e)) });
  return (
    <div className="stack" style={{ gap: "var(--space-sm)" }}>
      <form className="stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        save.mutate({ params: { path: { item_id: item.id } }, body: { price: Math.round(Number(f.get("price")) * 100), prep_minutes: Number(f.get("prep")), station_id: String(f.get("station") ?? "") || null, description: String(f.get("description") ?? ""), modifier_group_ids: f.getAll("groups").map(String), active: f.get("active") === "on" } });
      }}>
        <div className="row"><Field label="Price in rupees" name="price" type="number" step="0.01" min={0} defaultValue={item.price / 100} /><Field label="Prep minutes" name="prep" type="number" min={1} defaultValue={item.prep_minutes} /></div>
        <Field label="Description" name="description" defaultValue={item.description ?? ""} />
        <label className="small">Station <select name="station" className="input" defaultValue={item.station_id ?? ""}><option value="">None</option>{(stations.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        {(groups.data ?? []).length > 0 && <fieldset className="stack" style={{ border: 0, padding: 0, gap: "var(--space-2xs)" }}><legend className="small muted">Choices and add-ons</legend>{(groups.data ?? []).map((g) => <label key={g.id} className="small"><input type="checkbox" name="groups" value={g.id} defaultChecked={item.modifier_groups.some((m) => m.id === g.id)} /> {g.name}</label>)}</fieldset>}
        <label className="small"><input type="checkbox" name="active" defaultChecked={item.active} /> Shown on the menu</label>
        <div className="row"><Button type="submit" variant="primary" disabled={save.isPending}>Save</Button><Button onClick={onDone}>Close</Button></div>
      </form>
      <Recipe item={item} onError={onError} />
    </div>
  );
}

export function MenuAdmin() {
  const menu = $api.useQuery("get", "/api/v1/menu", { params: { query: { include_inactive: true } } });
  const [cat, setCat] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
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
                  <thead><tr><th>Dish</th><th>Tags</th><th className="num">Price</th><th>Available</th><th /></tr></thead>
                  <tbody>
                    {current?.items.map((m) => (
                      <Fragment key={m.id}><tr>
                        <td><span className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} role="img" aria-label={m.veg ? "Veg" : "Non-veg"} />{m.name}</span><span className="muted xs">{m.description}</span></td>
                        <td className="row">{m.tags.map((t) => <Chip key={t}>{t}</Chip>)}{m.stock_blocked && <Chip tone="bad">Out of stock</Chip>}</td>
                        <td className="num">{m.variants.length > 0 ? m.variants.map((v) => rupees(v.price)).join(" / ") : rupees(m.price)}</td>
                        <td><Button size="sm" aria-pressed={m.available} onClick={() => availability.mutate({ params: { path: { item_id: m.id } }, body: { available: !m.available } })}>{m.available ? "On" : "Sold out"}</Button></td>
                        <td><Button size="sm" onClick={() => setEditing(editing === m.id ? null : m.id)}>{editing === m.id ? "Close" : "Edit"}</Button></td>
                      </tr>
                      {editing === m.id && <tr><td colSpan={5}><DishEditor item={m} onDone={() => setEditing(null)} onError={setMessage} /></td></tr>}
                      </Fragment>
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
