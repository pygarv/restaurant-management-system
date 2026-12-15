import { useState } from "react";
import { Async, PageHead, Panel, Field, Button, Chip, Notice } from "@rms/ui";
import { $api, errorMessage, refresh, send, useLoose } from "../api";

type Settings = Record<string, unknown>;
const TEXT = [["google_review_link", "Google review link"], ["owner_phone", "Owner WhatsApp number (for alerts)"]] as const;
const NUMBER = [["prep_target_minutes", "Target prep time, minutes"], ["large_order_alert_paise", "Large order alert, in paise"], ["service_charge_percent", "Service charge, percent"]] as const;
const FLAGS: Record<string, string> = { printing: "Printing", reservations: "Reservations", inventory: "Recipe inventory", loyalty: "Loyalty points", wallet: "Wallet", campaigns: "Campaigns", auto_sold_out: "Auto sold-out from stock" };

function PrintJobs() {
  const jobs = $api.useQuery("get", "/api/v1/print/jobs", { params: { query: { limit: 20 } } });
  const retry = $api.useMutation("post", "/api/v1/print/jobs/{job_id}/retry", { onSuccess: () => refresh("/print") });
  const test = $api.useMutation("post", "/api/v1/print/test", { onSuccess: () => refresh("/print") });
  return (
    <Panel title="Print jobs" actions={<Button size="sm" onClick={() => test.mutate({ body: {} })}>Test print</Button>}>
      <Async query={jobs} isEmpty={(j) => j.length === 0} emptyTitle="Nothing printed yet">
        {(list) => (
          <table className="table">
            <tbody>
              {list.map((j) => (
                <tr key={j.id}>
                  <td>{j.title}<span className="muted xs">{j.error}</span></td>
                  <td>{j.printer_name ?? "default"}</td>
                  <td><Chip tone={j.status === "printed" ? "ok" : j.status === "failed" ? "bad" : "amber"}>{j.status}</Chip></td>
                  <td>{j.status === "failed" && <Button size="sm" onClick={() => retry.mutate({ params: { path: { job_id: j.id } } })}>Retry</Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Async>
    </Panel>
  );
}

export function SettingsScreen() {
  const settings = useLoose<Settings>("/api/v1/settings");
  const flags = useLoose<Record<string, boolean>>("/api/v1/flags");
  const devices = $api.useQuery("get", "/api/v1/devices");
  const [message, setMessage] = useState("");
  const [ok, setOk] = useState("");
  const [token, setToken] = useState("");
  const register = $api.useMutation("post", "/api/v1/devices", {
    onSuccess: (d) => { setToken(d.token); refresh("/devices"); },
    onError: (e) => setMessage(errorMessage(e)),
  });
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    try {
      for (const [key] of TEXT) await send("PUT", `/api/v1/settings/${key}`, { value: String(f.get(key) ?? "") });
      for (const [key] of NUMBER) if (f.get(key) !== null && f.get(key) !== "") await send("PUT", `/api/v1/settings/${key}`, { value: Number(f.get(key)) });
      setMessage("");
      setOk("Saved.");
      refresh("/settings");
    } catch (err) {
      setOk("");
      setMessage(errorMessage(err));
    }
  };
  const flip = async (key: string, on: boolean) => {
    try {
      await send("PUT", `/api/v1/flags/${key}`, { enabled: on });
      refresh("/flags");
    } catch (err) {
      setMessage(errorMessage(err));
    }
  };
  return (
    <>
      <PageHead title="Settings" sub="Outlet options, features and devices for this deployment." />
      <Notice>{message}</Notice>
      <Notice tone="ok">{ok}</Notice>
      <div className="grid grid--2">
        <Panel title="Outlet">
          <Async query={settings}>
            {(s) => (
              <form className="panel__body stack" onSubmit={(e) => void save(e)} style={{ gap: "var(--space-xs)" }}>
                {TEXT.map(([k, label]) => <Field key={k} label={label} name={k} defaultValue={String(s[k] ?? "")} />)}
                {NUMBER.map(([k, label]) => <Field key={k} label={label} name={k} type="number" defaultValue={Number(s[k] ?? 0)} />)}
                <Button type="submit" variant="primary">Save</Button>
              </form>
            )}
          </Async>
        </Panel>
        <Panel title="Features">
          <Async query={flags}>
            {(f) => (
              <table className="table">
                <tbody>
                  {Object.entries(FLAGS).filter(([k]) => k in f).map(([k, label]) => (
                    <tr key={k}><td>{label}</td><td><Button size="sm" aria-pressed={f[k]} onClick={() => void flip(k, !f[k])}>{f[k] ? "On" : "Off"}</Button></td></tr>
                  ))}
                </tbody>
              </table>
            )}
          </Async>
        </Panel>
        <Panel title="Devices" meta="Tablets, kitchen screens and the print agent">
          <Async query={devices} isEmpty={(d) => d.length === 0} emptyTitle="No devices yet">
            {(rows) => (
              <table className="table"><tbody>{rows.map((d) => <tr key={d.id}><td>{d.name}</td><td className="muted">{d.kind}</td><td>{d.active ? "active" : "off"}</td></tr>)}</tbody></table>
            )}
          </Async>
          <form className="panel__body row" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); register.mutate({ body: { name: String(f.get("name")), kind: String(f.get("kind")) } }); e.currentTarget.reset(); }}>
            <Field label="Name" name="name" required />
            <label className="small">Kind <select name="kind" className="input"><option value="printer_agent">Print agent</option><option value="counter">Counter tablet</option><option value="kds">Kitchen screen</option><option value="tablet">Tablet</option></select></label>
            <Button type="submit" size="sm">Register</Button>
          </form>
          {token && <div className="panel__body"><Notice tone="ok">Copy this token now, it is shown once: {token}</Notice></div>}
        </Panel>
      </div>
      <PrintJobs />
    </>
  );
}
