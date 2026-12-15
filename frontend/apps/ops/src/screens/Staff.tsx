import { useState } from "react";
import { dateOf, timeOf } from "@rms/api";
import { Async, PageHead, Panel, Button, Chip, Tabs, Notice } from "@rms/ui";
import { $api, errorMessage, refresh, useLoose } from "../api";

type Tab = "today" | "roster" | "leave" | "payroll";
const week = () => {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  return [start, new Date(start.getTime() + 7 * 86400000)];
};

function Today() {
  const staff = $api.useQuery("get", "/api/v1/staff");
  const now = $api.useQuery("get", "/api/v1/attendance/now");
  const [message, setMessage] = useState("");
  const done = { onSuccess: () => refresh("/attendance"), onError: (e: unknown) => setMessage(errorMessage(e)) };
  const clockIn = $api.useMutation("post", "/api/v1/attendance/clock-in", done);
  const clockOut = $api.useMutation("post", "/api/v1/attendance/clock-out", done);
  return (
    <div className="panel__body stack">
      <div className="row"><Button onClick={() => clockIn.mutate({})}>Clock me in</Button><Button onClick={() => clockOut.mutate({})}>Clock me out</Button></div>
      <Notice>{message}</Notice>
      <Async query={staff} isEmpty={(s) => s.length === 0}>
        {(rows) => (
          <table className="table">
            <thead><tr><th>Name</th><th>Role</th><th>Clocked in</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((s) => {
                const a = now.data?.find((x) => x.user_id === s.id && !x.clock_out);
                return (
                  <tr key={s.id}>
                    <td>{s.name}</td><td className="muted">{s.role}</td>
                    <td className="measured instrument">{a ? timeOf(a.clock_in) : "n/a"}</td>
                    <td>{!s.active ? <Chip>inactive</Chip> : a ? <Chip tone={a.late_minutes > 0 ? "amber" : "ok"}>{a.late_minutes > 0 ? `late ${a.late_minutes} min` : "on shift"}</Chip> : <Chip>off</Chip>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Async>
    </div>
  );
}

function Roster() {
  const [from, to] = week();
  const shifts = $api.useQuery("get", "/api/v1/shifts", { params: { query: { start: from.toISOString(), end: to.toISOString() } } });
  return (
    <Async query={shifts} isEmpty={(s) => s.length === 0} emptyTitle="No shifts this week" emptyBody="Plan shifts through the roster API or copy last week.">
      {(rows) => (
        <table className="table">
          <thead><tr><th>Name</th><th>Day</th><th>Shift</th><th>Label</th></tr></thead>
          <tbody>{rows.map((s) => <tr key={s.id}><td>{s.user_name}</td><td>{dateOf(s.starts_at)}</td><td className="measured">{timeOf(s.starts_at)} to {timeOf(s.ends_at)}</td><td className="muted">{s.label}</td></tr>)}</tbody>
        </table>
      )}
    </Async>
  );
}

function Leave() {
  const leave = $api.useQuery("get", "/api/v1/leave", { params: { query: {} } });
  const [message, setMessage] = useState("");
  const decide = $api.useMutation("post", "/api/v1/leave/{leave_id}/decide", { onSuccess: () => refresh("/leave"), onError: (e) => setMessage(errorMessage(e)) });
  return (
    <>
      <Notice>{message}</Notice>
      <Async query={leave} isEmpty={(l) => l.length === 0} emptyTitle="No leave requests">
        {(rows) => (
          <table className="table">
            <thead><tr><th>Name</th><th>Type</th><th>Dates</th><th className="num">Days</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.id}>
                  <td>{l.user_name}</td><td>{l.kind}</td><td className="measured">{dateOf(l.from_date)} to {dateOf(l.to_date)}</td><td className="num">{l.days}</td>
                  <td><Chip tone={l.status === "approved" ? "ok" : l.status === "pending" ? "amber" : "neutral"}>{l.status}</Chip></td>
                  <td className="row">{l.status === "pending" && <><Button size="sm" variant="primary" onClick={() => decide.mutate({ params: { path: { leave_id: l.id } }, body: { approve: true } })}>Approve</Button><Button size="sm" variant="ghost" onClick={() => decide.mutate({ params: { path: { leave_id: l.id } }, body: { approve: false } })}>Decline</Button></>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Async>
    </>
  );
}

function Payroll() {
  const runs = useLoose<{ id: string; month: string; status: string }[]>("/api/v1/payroll/runs");
  return (
    <Async query={runs} isEmpty={(r) => r.length === 0} emptyTitle="No payroll runs yet" emptyBody="A run is built from attendance and pay settings at month end.">
      {(rows) => (
        <table className="table">
          <thead><tr><th>Month</th><th>Status</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id}><td>{r.month}</td><td><Chip tone={r.status === "final" ? "ok" : "amber"}>{r.status}</Chip></td></tr>)}</tbody>
        </table>
      )}
    </Async>
  );
}

export function StaffScreen() {
  const [tab, setTab] = useState<Tab>("today");
  return (
    <>
      <PageHead title="Staff" sub="Who is on, the week's roster, leave and payroll." />
      <Panel>
        <Tabs label="Staff views" value={tab} onChange={setTab} tabs={[{ value: "today", label: "Today" }, { value: "roster", label: "Roster" }, { value: "leave", label: "Leave" }, { value: "payroll", label: "Payroll" }]} />
        {tab === "today" && <Today />}
        {tab === "roster" && <Roster />}
        {tab === "leave" && <Leave />}
        {tab === "payroll" && <Payroll />}
      </Panel>
    </>
  );
}
