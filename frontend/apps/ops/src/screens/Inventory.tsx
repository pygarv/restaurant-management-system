import { ingredients, rupees } from "@rms/data";
import { PageHead, Panel, Button, Chip, Stat } from "@rms/ui";

export function Inventory() {
  const low = ingredients.filter((i) => i.stock < i.reorderAt);
  const value = ingredients.reduce((s, i) => s + i.stock * i.costPerUnit, 0);
  return (
    <>
      <PageHead title="Inventory" sub="Stock moves on its own when a dish is ordered. You only record purchases and wastage." actions={<><Button>Record wastage</Button><Button variant="primary">Add purchase</Button></>} />
      <div className="stack">
        <div className="readings">
          <Stat label="Stock value" value={rupees(value)} />
          <Stat label="Below reorder" value={low.length} />
          <Stat label="Deducted today" value="143" unit="orders" />
          <Stat label="Wastage this week" value={rupees(214000)} />
        </div>
        <Panel title="Ingredients" meta="Live, from today's orders">
          <table className="table">
            <thead><tr><th>Ingredient</th><th className="num">In stock</th><th className="num">Used today</th><th className="num">Reorder at</th><th className="num">Cost per unit</th><th>Status</th></tr></thead>
            <tbody>
              {ingredients.map((i) => (
                <tr key={i.id} className={i.stock < i.reorderAt ? "row--minus" : undefined}>
                  <td>{i.name}</td>
                  <td className="num">{i.stock} {i.unit}</td>
                  <td className="num">{i.usedToday} {i.unit}</td>
                  <td className="num muted">{i.reorderAt} {i.unit}</td>
                  <td className="num muted">{rupees(i.costPerUnit)}</td>
                  <td>{i.stock < i.reorderAt ? <Chip tone="bad">Order now</Chip> : i.stock < i.reorderAt * 1.5 ? <Chip tone="amber">Watch</Chip> : <Chip tone="ok">Fine</Chip>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="Recipe, butter chicken" meta="One portion">
          <table className="table">
            <thead><tr><th>Ingredient</th><th className="num">Quantity</th><th className="num">Cost</th></tr></thead>
            <tbody>
              <tr><td>Chicken, curry cut</td><td className="num">220 g</td><td className="num">{rupees(5280)}</td></tr>
              <tr><td>Butter</td><td className="num">30 g</td><td className="num">{rupees(1560)}</td></tr>
              <tr><td>Cream</td><td className="num">60 ml</td><td className="num">{rupees(1560)}</td></tr>
              <tr><td>Makhani base, sub-recipe</td><td className="num">150 g</td><td className="num">{rupees(2100)}</td></tr>
              <tr><td><strong>Food cost</strong></td><td className="num muted">of {rupees(48000)}</td><td className="num"><strong>{rupees(10500)}, 22%</strong></td></tr>
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
