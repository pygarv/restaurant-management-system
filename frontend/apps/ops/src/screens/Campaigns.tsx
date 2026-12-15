import { useState } from "react";
import { campaigns as seed, rupees, type Campaign } from "@rms/data";
import { PageHead, Panel, Button, Chip, Stat } from "@rms/ui";

export function Campaigns() {
  const [list, setList] = useState<Campaign[]>(seed);
  const set = (id: string, status: Campaign["status"]) => setList((l) => l.map((c) => (c.id === id ? { ...c, status } : c)));
  const proposed = list.filter((c) => c.status === "proposed");
  const running = list.filter((c) => c.status !== "proposed");
  return (
    <>
      <PageHead title="Campaigns" sub="The planner proposes. You approve. WhatsApp sends within consent, caps and budget." actions={<><Button>Pause all sends</Button><Button variant="primary">Ask for new proposals</Button></>} />
      <div className="stack">
        <div className="readings">
          <Stat label="Budget left, December" value={rupees(1840000)} />
          <Stat label="Sent this month" value="1,329" />
          <Stat label="Redeemed" value="98" />
          <Stat label="Revenue attributed" value={rupees(7804000)} />
        </div>
        <section className="stack" aria-label="Proposals">
          <h2>Waiting for your approval</h2>
          {proposed.length === 0 && <p className="muted">Nothing waiting. Ask for new proposals or let the weekly run bring some.</p>}
          <div className="grid grid--2">
            {proposed.map((c) => (
              <Panel key={c.id} title={c.name} meta={c.trigger}>
                <div className="panel__body stack">
                  <div className="spread small"><span className="muted">Audience</span><span>{c.audience}, <span className="measured">{c.size}</span> people</span></div>
                  <div className="spread small"><span className="muted">Offer</span><span>{c.offer}</span></div>
                  <div className="spread small"><span className="muted">Cost</span><span className="measured">{rupees(c.size * 80)} at 0.80 per message</span></div>
                  <p className="bubble">{c.message}</p>
                  <div className="row"><Button variant="primary" onClick={() => set(c.id, "approved")}>Approve and schedule</Button><Button>Edit</Button><Button variant="ghost" onClick={() => setList((l) => l.filter((x) => x.id !== c.id))}>Reject</Button></div>
                </div>
              </Panel>
            ))}
          </div>
        </section>
        <Panel title="Running and done">
          <table className="table">
            <thead><tr><th>Campaign</th><th>Status</th><th className="num">Sent</th><th className="num">Redeemed</th><th className="num">Revenue</th><th className="num">Cost</th></tr></thead>
            <tbody>
              {running.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}<br /><span className="muted xs">{c.audience}</span></td>
                  <td><Chip tone={c.status === "running" ? "cool" : c.status === "approved" ? "amber" : "ok"}>{c.status}</Chip></td>
                  <td className="num">{c.sent ?? c.size}</td><td className="num">{c.redeemed ?? "n/a"}</td>
                  <td className="num">{c.revenue ? rupees(c.revenue) : "n/a"}</td><td className="num muted">{c.cost ? rupees(c.cost) : rupees(c.size * 80)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}
