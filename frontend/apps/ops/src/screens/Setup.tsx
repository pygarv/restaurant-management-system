import { useState } from "react";
import { rupees } from "@rms/api";
import { Async, Button, Chip, Field, PageHead, Panel, Tabs, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

type Tab = "floor" | "menu" | "offers" | "suppliers";

function useDone(setMessage: (m: string) => void, ...paths: string[]) {
  return { onSuccess: () => { setMessage(""); refresh(...paths); }, onError: (e: unknown) => setMessage(errorMessage(e)) };
}

function FloorSetup({ setMessage }: { setMessage: (m: string) => void }) {
  const sections = $api.useQuery("get", "/api/v1/sections");
  const tables = $api.useQuery("get", "/api/v1/tables");
  const done = useDone(setMessage, "/sections", "/tables", "/floor");
  const addSection = $api.useMutation("post", "/api/v1/sections", done);
  const patchSection = $api.useMutation("patch", "/api/v1/sections/{section_id}", done);
  const bulk = $api.useMutation("post", "/api/v1/tables/bulk", done);
  const rotate = $api.useMutation("post", "/api/v1/tables/{table_id}/rotate-qr", done);
  return (
    <div className="stack">
      <Panel title="Sections" meta="Areas such as Main hall, Terrace or Family room">
        <Async query={sections} isEmpty={(s) => s.length === 0} emptyTitle="No sections yet">
          {(list) => (
            <table className="table">
              <tbody>
                {list.map((s) => (
                  <tr key={s.id}>
                    <td>{s.name}</td>
                    <td><Button size="sm" onClick={() => patchSection.mutate({ params: { path: { section_id: s.id } }, body: { active: !s.active } })}>{s.active ? "Hide" : "Show"}</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Async>
        <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); addSection.mutate({ body: { name: String(f.get("name")) } }); e.currentTarget.reset(); }}>
          <Field label="New section" name="name" required />
          <Button type="submit" variant="primary">Add</Button>
        </form>
      </Panel>
      <Panel title="Add tables" meta="Numbers continue from the last table">
        <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); bulk.mutate({ body: { count: Number(f.get("count")), seats: Number(f.get("seats")), section_id: String(f.get("section") ?? "") || null } }); }}>
          <Field label="How many" name="count" type="number" min={1} max={100} defaultValue={4} required />
          <Field label="Seats each" name="seats" type="number" min={1} max={30} defaultValue={4} required />
          <label className="small">Section <select name="section" className="input"><option value="">None</option>{(sections.data ?? []).filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <Button type="submit" variant="primary" disabled={bulk.isPending}>Add tables</Button>
        </form>
      </Panel>
      <Panel title="Table codes" meta="Replace a code if a printed one is lost or misused">
        <Async query={tables} isEmpty={(t) => t.length === 0}>
          {(list) => (
            <table className="table">
              <tbody>
                {list.map((t) => (
                  <tr key={t.id}>
                    <td>Table {t.label ?? t.number}</td>
                    <td className="num">{t.seats} seats</td>
                    <td><Button size="sm" onClick={() => { if (window.confirm(`Replace the QR code for table ${t.number}? The printed one stops working.`)) rotate.mutate({ params: { path: { table_id: t.id } } }); }}>New code</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Async>
      </Panel>
    </div>
  );
}

function MenuSetup({ setMessage }: { setMessage: (m: string) => void }) {
  const categories = $api.useQuery("get", "/api/v1/categories");
  const stations = $api.useQuery("get", "/api/v1/stations");
  const groups = $api.useQuery("get", "/api/v1/modifier-groups");
  const done = useDone(setMessage, "/categories", "/stations", "/modifier-groups", "/menu");
  const addCategory = $api.useMutation("post", "/api/v1/categories", done);
  const patchCategory = $api.useMutation("patch", "/api/v1/categories/{category_id}", done);
  const addStation = $api.useMutation("post", "/api/v1/stations", done);
  const patchStation = $api.useMutation("patch", "/api/v1/stations/{station_id}", done);
  const addGroup = $api.useMutation("post", "/api/v1/modifier-groups", done);
  return (
    <div className="stack">
      <Panel title="Categories">
        <Async query={categories} isEmpty={(c) => c.length === 0} emptyTitle="No categories yet">
          {(list) => <table className="table"><tbody>{list.map((c) => <tr key={c.id}><td>{c.name}</td><td><Button size="sm" onClick={() => patchCategory.mutate({ params: { path: { category_id: c.id } }, body: { active: !c.active } })}>{c.active ? "Hide" : "Show"}</Button></td></tr>)}</tbody></table>}
        </Async>
        <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); addCategory.mutate({ body: { name: String(new FormData(e.currentTarget).get("name")), sort_order: (categories.data?.length ?? 0) + 1 } }); e.currentTarget.reset(); }}>
          <Field label="New category" name="name" required /><Button type="submit" variant="primary">Add</Button>
        </form>
      </Panel>
      <Panel title="Kitchen stations" meta="Each dish goes to one station. The printer name must match the print agent setting.">
        <Async query={stations} isEmpty={(s) => s.length === 0} emptyTitle="No stations yet">
          {(list) => <table className="table"><tbody>{list.map((s) => <tr key={s.id}><td>{s.name}</td><td>{s.printer_name ? <Chip>{s.printer_name}</Chip> : <span className="muted small">No printer</span>}</td><td><Button size="sm" onClick={() => patchStation.mutate({ params: { path: { station_id: s.id } }, body: { active: !s.active } })}>{s.active ? "Hide" : "Show"}</Button></td></tr>)}</tbody></table>}
        </Async>
        <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); addStation.mutate({ body: { name: String(f.get("name")), printer_name: String(f.get("printer") ?? "") || null, sort_order: (stations.data?.length ?? 0) + 1 } }); e.currentTarget.reset(); }}>
          <Field label="Station name" name="name" required /><Field label="Printer name" name="printer" help="Optional" /><Button type="submit" variant="primary">Add</Button>
        </form>
      </Panel>
      <Panel title="Choices and add-ons" meta="Groups such as Spice level or Extra toppings, attached to dishes in the Menu screen">
        <Async query={groups} isEmpty={(g) => g.length === 0} emptyTitle="No groups yet">
          {(list) => <table className="table"><tbody>{list.map((g) => <tr key={g.id}><td>{g.name}<span className="muted xs">pick {g.min_select} to {g.max_select}</span></td><td>{g.options.map((o) => <Chip key={o.id}>{o.name}{o.price_delta ? ` +${rupees(o.price_delta)}` : ""}</Chip>)}</td></tr>)}</tbody></table>}
        </Async>
        <form className="panel__body stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const options = String(f.get("options")).split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [name, price] = x.split(":"); return { name: (name ?? "").trim(), price_delta: Math.round(Number(price ?? 0) * 100) }; });
          addGroup.mutate({ body: { name: String(f.get("name")), min_select: Number(f.get("min")), max_select: Number(f.get("max")), options } });
          e.currentTarget.reset();
        }}>
          <Field label="Group name" name="name" required />
          <Field label="Options" name="options" required help="Comma separated, with an optional price in rupees after a colon. Example: Mild, Medium, Extra cheese:30" />
          <div className="row"><Field label="Pick at least" name="min" type="number" min={0} defaultValue={0} /><Field label="Pick at most" name="max" type="number" min={1} defaultValue={1} /></div>
          <Button type="submit" variant="primary">Add group</Button>
        </form>
      </Panel>
    </div>
  );
}

function OfferSetup({ setMessage }: { setMessage: (m: string) => void }) {
  const offers = $api.useQuery("get", "/api/v1/offers");
  const done = useDone(setMessage, "/offers");
  const add = $api.useMutation("post", "/api/v1/offers", done);
  const patch = $api.useMutation("patch", "/api/v1/offers/{offer_id}", done);
  return (
    <div className="stack">
      <Panel title="Offer codes" meta="Guests enter these on the bill. Campaigns also create codes.">
        <Async query={offers} isEmpty={(o) => o.length === 0} emptyTitle="No offers yet">
          {(list) => (
            <table className="table">
              <thead><tr><th>Code</th><th>Gives</th><th className="num">Used</th><th /></tr></thead>
              <tbody>
                {list.map((o) => (
                  <tr key={o.id}>
                    <td><strong>{o.code}</strong><span className="muted xs">{o.description}</span></td>
                    <td>{o.kind === "percent" ? `${o.value / 100}% off` : `${rupees(o.value)} off`}{o.valid_till ? `, till ${o.valid_till}` : ""}</td>
                    <td className="num">{o.redeemed ?? 0}{o.max_redemptions ? ` / ${o.max_redemptions}` : ""}</td>
                    <td><Button size="sm" onClick={() => patch.mutate({ params: { path: { offer_id: o.id } }, body: { active: !o.active } })}>{o.active ? "Stop" : "Resume"}</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Async>
      </Panel>
      <Panel title="New offer">
        <form className="panel__body stack" style={{ gap: "var(--space-xs)" }} onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const kind = String(f.get("kind"));
          // Percent is stored in basis points and amounts in paise, so both scale by 100.
          const value = Math.round(Number(f.get("value")) * 100);
          add.mutate({ body: { code: String(f.get("code")), kind, value, description: String(f.get("description") ?? ""), min_bill: Math.round(Number(f.get("min") || 0) * 100), valid_till: String(f.get("till") ?? "") || null } });
          e.currentTarget.reset();
        }}>
          <Field label="Code" name="code" required help="Letters and numbers, for example WELCOME10" />
          <label className="small">Type <select name="kind" className="input"><option value="percent">Percent off</option><option value="amount">Rupees off</option></select></label>
          <Field label="Value" name="value" type="number" min={1} step="0.01" required help="Percent, or rupees" />
          <Field label="Minimum bill in rupees" name="min" type="number" min={0} />
          <Field label="Valid till" name="till" type="date" />
          <Field label="Description" name="description" />
          <Button type="submit" variant="primary">Create offer</Button>
        </form>
      </Panel>
    </div>
  );
}

function SupplierSetup({ setMessage }: { setMessage: (m: string) => void }) {
  const suppliers = $api.useQuery("get", "/api/v1/suppliers");
  const add = $api.useMutation("post", "/api/v1/suppliers", useDone(setMessage, "/suppliers"));
  return (
    <Panel title="Suppliers">
      <Async query={suppliers} isEmpty={(s) => s.length === 0} emptyTitle="No suppliers yet">
        {(list) => <table className="table"><tbody>{list.map((s) => <tr key={s.id}><td>{s.name}</td><td className="muted">{s.phone}</td></tr>)}</tbody></table>}
      </Async>
      <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); add.mutate({ body: { name: String(f.get("name")), phone: String(f.get("phone") ?? "") || null } }); e.currentTarget.reset(); }}>
        <Field label="Name" name="name" required /><Field label="Phone" name="phone" type="tel" /><Button type="submit" variant="primary">Add</Button>
      </form>
    </Panel>
  );
}

export function Setup() {
  const [tab, setTab] = useState<Tab>("floor");
  const [message, setMessage] = useState("");
  return (
    <>
      <PageHead title="Setup" sub="Tables, menu structure, offers and suppliers." />
      <Notice>{message}</Notice>
      <Tabs label="Setup" value={tab} onChange={setTab} tabs={[{ value: "floor", label: "Floor" }, { value: "menu", label: "Menu structure" }, { value: "offers", label: "Offers" }, { value: "suppliers", label: "Suppliers" }]} />
      {tab === "floor" && <FloorSetup setMessage={setMessage} />}
      {tab === "menu" && <MenuSetup setMessage={setMessage} />}
      {tab === "offers" && <OfferSetup setMessage={setMessage} />}
      {tab === "suppliers" && <SupplierSetup setMessage={setMessage} />}
    </>
  );
}
