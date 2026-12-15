import { useState } from "react";
import { dateOf, rupees } from "@rms/api";
import { Async, PageHead, Panel, Button, Chip, Stat, Notice } from "@rms/ui";
import { $api, errorMessage, refresh, send, useLoose } from "../api";

type Settings = Record<string, unknown>;
interface Row { campaign: string; sent: number; redeemed: number; revenue: number; cost: number; net_gain: number }

function Journeys() {
  const journeys = $api.useQuery("get", "/api/v1/journeys");
  const done = { onSuccess: () => refresh("/journeys"), onError: () => undefined };
  const approve = $api.useMutation("post", "/api/v1/journeys/{journey_id}/approve", done);
  const patch = $api.useMutation("patch", "/api/v1/journeys/{journey_id}", done);
  return (
    <Panel title="Automatic messages" meta="Birthday, anniversary and win-back. Each needs approval before it runs.">
      <Async query={journeys} isEmpty={(j) => j.length === 0} emptyTitle="No journeys set up">
        {(list) => (
          <table className="table">
            <tbody>
              {list.map((j) => (
                <tr key={j.id}>
                  <td><strong>{j.kind}</strong><span className="muted xs">{j.message}</span></td>
                  <td><Chip tone={j.approved && j.active ? "ok" : "neutral"}>{!j.approved ? "Needs approval" : j.active ? "Running" : "Paused"}</Chip></td>
                  <td className="row">
                    {!j.approved && <Button size="sm" variant="primary" onClick={() => approve.mutate({ params: { path: { journey_id: j.id } } })}>Approve</Button>}
                    {j.approved && <Button size="sm" onClick={() => patch.mutate({ params: { path: { journey_id: j.id } }, body: { active: !j.active } })}>{j.active ? "Pause" : "Resume"}</Button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Async>
    </Panel>
  );
}

function MessageLog() {
  const messages = $api.useQuery("get", "/api/v1/messages", { params: { query: { limit: 20 } } });
  return (
    <Panel title="Recent messages">
      <Async query={messages} isEmpty={(m) => m.length === 0} emptyTitle="Nothing sent yet">
        {(list) => <table className="table"><tbody>{list.map((m) => <tr key={m.id}><td className="measured instrument">{dateOf(m.created_at)}</td><td>{m.template}</td><td><Chip tone={m.status === "failed" ? "bad" : m.status === "skipped" ? "neutral" : "ok"}>{m.status}</Chip></td><td className="muted small">{m.skip_reason ?? m.error}</td></tr>)}</tbody></table>}
      </Async>
    </Panel>
  );
}

export function Campaigns() {
  const list = $api.useQuery("get", "/api/v1/campaigns", { params: { query: {} } });
  const results = useLoose<Row[]>("/api/v1/reports/campaigns", { from: new Date(Date.now() - 89 * 86400000).toISOString().slice(0, 10) });
  const settings = useLoose<Settings>("/api/v1/settings");
  const [message, setMessage] = useState("");
  const [ok, setOk] = useState("");
  const done = { onSuccess: () => { setMessage(""); refresh("/campaigns", "/reports", "/messages"); }, onError: (e: unknown) => { setOk(""); setMessage(errorMessage(e)); } };
  const plan = $api.useMutation("post", "/api/v1/campaigns/plan", { ...done, onSuccess: (r) => { done.onSuccess(); setOk(`${r.drafts.length} proposals ready, ${r.rejected.length} dropped by the checks.`); } });
  const approve = $api.useMutation("post", "/api/v1/campaigns/{campaign_id}/approve", done);
  const reject = $api.useMutation("post", "/api/v1/campaigns/{campaign_id}/reject", done);
  const paused = Boolean(settings.data?.["campaigns.paused"]);
  const togglePause = async () => {
    try {
      await send("PUT", "/api/v1/settings/campaigns.paused", { value: !paused });
      refresh("/settings");
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };
  return (
    <>
      <PageHead title="Campaigns" sub="The planner proposes. You approve. WhatsApp sends within consent, caps and budget." actions={<><Button onClick={() => void togglePause()}>{paused ? "Resume sends" : "Pause all sends"}</Button><Button variant="primary" disabled={plan.isPending} onClick={() => plan.mutate({})}>{plan.isPending ? "Thinking" : "Ask for new proposals"}</Button></>} />
      <Notice>{message}</Notice>
      <Notice tone="ok">{ok}</Notice>
      {paused && <Notice>Sends are paused. Nothing will go out until you resume.</Notice>}
      <Async query={list} isEmpty={(l) => l.length === 0} emptyTitle="No campaigns yet" emptyBody="Ask for proposals to get started.">
        {(rows) => {
          const drafts = rows.filter((c) => c.status === "draft");
          const rest = rows.filter((c) => c.status !== "draft");
          const total = results.data?.reduce((a, r) => ({ sent: a.sent + r.sent, redeemed: a.redeemed + r.redeemed, revenue: a.revenue + r.revenue }), { sent: 0, redeemed: 0, revenue: 0 });
          return (
            <div className="stack">
              <div className="readings">
                <Stat label="Sent, 90 days" value={total?.sent ?? 0} />
                <Stat label="Redeemed" value={total?.redeemed ?? 0} />
                <Stat label="Revenue from offers" value={rupees(total?.revenue ?? 0)} />
              </div>
              <section className="stack" aria-label="Proposals">
                <h2>Waiting for your approval</h2>
                {drafts.length === 0 && <p className="muted">Nothing waiting.</p>}
                <div className="grid grid--2">
                  {drafts.map((c) => (
                    <Panel key={c.id} title={c.name} meta={c.source === "ai" ? "Proposed by the planner" : "Written by staff"}>
                      <div className="panel__body stack">
                        {c.rationale && <p className="small muted">{c.rationale}</p>}
                        <div className="spread small"><span className="muted">Audience</span><span><span className="measured">{c.audience_size}</span> opted-in people</span></div>
                        {c.offer_spec && <div className="spread small"><span className="muted">Offer</span><span>{c.offer_spec.kind === "percent" ? `${Number(c.offer_spec.value) / 100}% off` : `${rupees(Number(c.offer_spec.value))} off`}</span></div>}
                        <p className="bubble">{c.message}</p>
                        <div className="row"><Button variant="primary" disabled={approve.isPending} onClick={() => approve.mutate({ params: { path: { campaign_id: c.id } } })}>Approve and send</Button><Button variant="ghost" onClick={() => reject.mutate({ params: { path: { campaign_id: c.id } } })}>Reject</Button></div>
                      </div>
                    </Panel>
                  ))}
                </div>
              </section>
              <Panel title="Sent and closed">
                <table className="table">
                  <thead><tr><th>Campaign</th><th>Status</th><th className="num">Audience</th><th className="num">Queued</th><th className="num">Skipped</th></tr></thead>
                  <tbody>{rest.map((c) => <tr key={c.id}><td>{c.name}</td><td><Chip tone={c.status === "sent" ? "ok" : "neutral"}>{c.status}</Chip></td><td className="num">{c.audience_size}</td><td className="num">{c.queued}</td><td className="num muted">{c.skipped}</td></tr>)}</tbody>
                </table>
              </Panel>
            </div>
          );
        }}
      </Async>
      <Journeys />
      <MessageLog />
    </>
  );
}
