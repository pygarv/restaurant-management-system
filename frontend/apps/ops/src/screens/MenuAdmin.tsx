import { useState } from "react";
import { menu, categories, rupees } from "@rms/data";
import { PageHead, Panel, Button, Tabs, Chip } from "@rms/ui";

export function MenuAdmin() {
  const [cat, setCat] = useState<string>("Starters");
  const [off, setOff] = useState<string[]>(menu.filter((m) => !m.available).map((m) => m.id));
  const toggle = (id: string) => setOff((o) => (o.includes(id) ? o.filter((x) => x !== id) : [...o, id]));
  return (
    <>
      <PageHead title="Menu" sub={`${menu.length} dishes across ${categories.length} categories. Changes reach guest phones in seconds.`} actions={<><Button>Print QR sheet</Button><Button variant="primary">Add dish</Button></>} />
      <Panel>
        <Tabs label="Category" value={cat} onChange={setCat} tabs={categories.map((c) => ({ value: c, label: c }))} />
        <table className="table">
          <thead><tr><th>Dish</th><th>Tags</th><th className="num">Price</th><th className="num">Food cost</th><th>Available</th><th></th></tr></thead>
          <tbody>
            {menu.filter((m) => m.category === cat).map((m) => (
              <tr key={m.id}>
                <td><span className="dish__name"><span className={`veg${m.veg ? "" : " veg--no"}`} role="img" aria-label={m.veg ? "Veg" : "Non-veg"} />{m.name}</span><span className="muted xs">{m.description}</span></td>
                <td className="row">{m.tags.map((t) => <Chip key={t}>{t}</Chip>)}</td>
                <td className="num">{rupees(m.price)}</td>
                <td className="num muted">{Math.round(28 + (m.price % 7) * 2)}%</td>
                <td><Button size="sm" aria-pressed={!off.includes(m.id)} onClick={() => toggle(m.id)}>{off.includes(m.id) ? "Sold out" : "On"}</Button></td>
                <td><Button size="sm" variant="ghost">Edit</Button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  );
}
