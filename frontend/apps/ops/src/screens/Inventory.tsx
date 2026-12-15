import { useState } from "react";
import { rupees } from "@rms/api";
import { Async, PageHead, Panel, Button, Chip, Stat, Field, Notice } from "@rms/ui";
import { $api, errorMessage, refresh, useLoose } from "../api";

interface Cost { item_id: string; name: string; price: number; cost: number; margin_percent: number | null }

export function Inventory() {
  const stock = $api.useQuery("get", "/api/v1/ingredients", { params: { query: {} } });
  const costs = useLoose<Cost[]>("/api/v1/inventory/food-cost");
  const [form, setForm] = useState<"purchase" | "wastage" | null>(null);
  const [message, setMessage] = useState("");
  const done = { onSuccess: () => { setMessage(""); setForm(null); refresh("/ingredients", "/inventory", "/purchases"); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
  const buy = $api.useMutation("post", "/api/v1/purchases", done);
  const waste = $api.useMutation("post", "/api/v1/inventory/wastage", done);

  return (
    <>
      <PageHead title="Inventory" sub="Stock moves on its own when a dish is ordered. You only record purchases and wastage." actions={<><Button onClick={() => setForm("wastage")}>Record wastage</Button><Button variant="primary" onClick={() => setForm("purchase")}>Add purchase</Button></>} />
      <Async query={stock} isEmpty={(s) => s.length === 0} emptyTitle="No ingredients yet" emptyBody="Add ingredients and recipes to track stock.">
        {(list) => {
          const low = list.filter((i) => i.low);
          const value = list.reduce((s, i) => s + i.stock * i.unit_cost, 0);
          return (
            <div className="stack">
              <div className="readings">
                <Stat label="Stock value" value={rupees(Math.round(value))} />
                <Stat label="Below reorder" value={low.length} />
                <Stat label="Ingredients" value={list.length} />
              </div>
              {form && (
                <Panel title={form === "purchase" ? "Add purchase" : "Record wastage"}>
                  <form className="panel__body stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    const ingredient_id = String(f.get("ingredient"));
                    const quantity = Number(f.get("qty"));
                    if (form === "purchase") buy.mutate({ body: { lines: [{ ingredient_id, quantity, cost: Math.round(Number(f.get("cost")) * 100) }] } });
                    else waste.mutate({ body: { ingredient_id, quantity, reason: String(f.get("reason") || "Wastage") } });
                  }}>
                    <label className="small">Ingredient <select name="ingredient" className="input">{list.map((i) => <option key={i.id} value={i.id}>{i.name} ({i.unit})</option>)}</select></label>
                    <Field label="Quantity" name="qty" type="number" step="any" min={0} required />
                    {form === "purchase" ? <Field label="Total paid in rupees" name="cost" type="number" step="0.01" min={0} required /> : <Field label="Reason" name="reason" />}
                    <Notice>{message}</Notice>
                    <Button type="submit" variant="primary">Save</Button>
                  </form>
                </Panel>
              )}
              <Panel title="Ingredients" meta="Live">
                <table className="table">
                  <thead><tr><th>Ingredient</th><th className="num">In stock</th><th className="num">Reorder at</th><th className="num">Cost per unit</th><th>Status</th></tr></thead>
                  <tbody>
                    {list.map((i) => (
                      <tr key={i.id} className={i.low ? "row--minus" : undefined}>
                        <td>{i.name}</td>
                        <td className="num">{Number(i.stock.toFixed(1))} {i.unit}</td>
                        <td className="num muted">{i.low_threshold} {i.unit}</td>
                        <td className="num muted">{(i.unit_cost / 100).toFixed(2)}</td>
                        <td>{i.low ? <Chip tone="bad">Order now</Chip> : <Chip tone="ok">Fine</Chip>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
              <Panel title="Food cost by dish" meta="From recipes">
                <Async query={costs} isEmpty={(c) => c.length === 0} emptyTitle="No recipes yet">
                  {(rows) => (
                    <table className="table">
                      <thead><tr><th>Dish</th><th className="num">Price</th><th className="num">Cost</th><th className="num">Margin</th></tr></thead>
                      <tbody>{rows.map((r) => <tr key={r.item_id}><td>{r.name}</td><td className="num">{rupees(r.price)}</td><td className="num">{rupees(Math.round(r.cost))}</td><td className="num">{r.margin_percent === null ? "n/a" : `${Math.round(r.margin_percent)}%`}</td></tr>)}</tbody>
                    </table>
                  )}
                </Async>
              </Panel>
            </div>
          );
        }}
      </Async>
    </>
  );
}
