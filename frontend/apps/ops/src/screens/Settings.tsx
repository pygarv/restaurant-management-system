import { PageHead, Panel, Field, Button, Chip } from "@rms/ui";

export function SettingsScreen() {
  return (
    <>
      <PageHead title="Settings" sub="Outlet, taxes, integrations and feature flags for this deployment." />
      <div className="grid grid--2">
        <Panel title="Outlet">
          <form className="panel__body stack" data-endpoint="" onSubmit={(e) => e.preventDefault()} style={{ gap: "var(--space-xs)" }}>
            <Field label="Restaurant name" name="name" defaultValue="Tadka House" />
            <Field label="GSTIN" name="gstin" defaultValue="07AAACT1234A1Z5" />
            <Field label="Google review link" name="review" type="url" placeholder="https://g.page/r/..." />
            <Field label="Target prep time" name="prep" type="number" inputMode="numeric" defaultValue={15} help="Minutes. Tickets turn red after this." />
            <Button type="submit" variant="primary">Save</Button>
          </form>
        </Panel>
        <Panel title="Integrations">
          <table className="table">
            <tbody>
              <tr><td>WhatsApp Business</td><td className="muted">+91 11 4000 1234</td><td><Chip tone="ok">Connected</Chip></td></tr>
              <tr><td>Payment gateway</td><td className="muted">Sandbox</td><td><Chip tone="amber">Demo only</Chip></td></tr>
              <tr><td>AI planner</td><td className="muted">OpenAI-compatible, configured</td><td><Chip tone="ok">Connected</Chip></td></tr>
              <tr><td>Print agent</td><td className="muted">Counter PC, 2 printers</td><td><Chip tone="ok">Online</Chip></td></tr>
            </tbody>
          </table>
        </Panel>
        <Panel title="Features">
          <table className="table">
            <tbody>
              {[["QR ordering", true], ["Kitchen display", true], ["Billing in this system", true], ["Reservations", true], ["Recipe inventory", true], ["Loyalty and wallet", true], ["AI campaigns", true], ["Takeaway and delivery", false]].map(([f, on]) => (
                <tr key={String(f)}><td>{f}</td><td><Button size="sm" aria-pressed={Boolean(on)}>{on ? "On" : "Off"}</Button></td></tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
