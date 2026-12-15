import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { minutesSince, timeOf } from "@rms/api";
import { Async, PageHead, Segmented, Button, Chip, Notice } from "@rms/ui";
import { $api, errorMessage, refresh } from "../api";

const label = { free: "Free", occupied: "Seated", reserved: "Reserved", cleaning: "Cleaning" } as const;
type State = keyof typeof label;

export function Floor() {
  const floor = $api.useQuery("get", "/api/v1/floor");
  const requests = $api.useQuery("get", "/api/v1/requests", { params: { query: { status: "open" } } });
  const [section, setSection] = useState("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const nav = useNavigate();
  const done = { onSuccess: () => refresh("/floor", "/tables"), onError: (e: unknown) => setMessage(errorMessage(e)) };
  const seat = $api.useMutation("post", "/api/v1/tables/{table_id}/seat", done);
  const clean = $api.useMutation("post", "/api/v1/tables/{table_id}/clean", done);
  const openBill = $api.useMutation("post", "/api/v1/sessions/{session_id}/bill", {
    onSuccess: () => { refresh("/bills"); nav("/billing"); },
    onError: (e: unknown) => setMessage(errorMessage(e)),
  });
  const move = $api.useMutation("post", "/api/v1/sessions/{session_id}/move", { ...done, onSuccess: () => { setSelected(null); refresh("/floor", "/tables"); } });
  const closeSession = $api.useMutation("post", "/api/v1/sessions/{session_id}/close", { ...done, onSuccess: () => { setSelected(null); refresh("/floor", "/tables"); } });
  const solve = $api.useMutation("post", "/api/v1/requests/{request_id}/resolve", { onSuccess: () => refresh("/requests") });

  return (
    <Async query={floor}>
      {(f) => {
        const shown = f.tables.filter((t) => section === "all" || t.table.section_id === section);
        const sel = f.tables.find((t) => t.table.id === selected);
        const seated = f.tables.filter((t) => t.state === "occupied").length;
        const open = requests.data ?? [];
        return (
          <>
            <PageHead
              title="Floor"
              sub={`${seated} tables seated, ${open.length} requests open.`}
              actions={<Segmented label="Section" value={section} onChange={setSection} options={[{ value: "all", label: "All" }, ...f.sections.map((s) => ({ value: s.id, label: s.name }))]} />}
            />
            {open.length > 0 && (
              <ul className="stack small" aria-label="Open requests">
                {open.map((r) => (
                  <li key={r.id} className="spread">
                    <span>Table {r.table_number ?? "?"}: {r.kind.replace("_", " ")}{r.note ? `, ${r.note}` : ""} <span className="muted xs">{minutesSince(r.created_at)} min</span></span>
                    <Button size="sm" onClick={() => solve.mutate({ params: { path: { request_id: r.id } } })}>Done</Button>
                  </li>
                ))}
              </ul>
            )}
            <div className="grid grid--side">
              <div className="floor" role="group" aria-label="Tables">
                {shown.map(({ table: t, state, session, reservation }) => {
                  const shownState: State = state as State;
                  return (
                    <button key={t.id} type="button" className={`tbl tbl--${session?.bill_requested_at ? "bill" : shownState}`} aria-pressed={selected === t.id} onClick={() => setSelected(t.id)} onDoubleClick={() => nav(`/floor/${t.id}`)}>
                      <span className="spread"><span className="tbl__num">{t.number}</span><span className="xs muted">{t.seats} seats</span></span>
                      <span className="small ink2">{session?.bill_requested_at ? "Bill asked" : label[shownState]}{session?.guests ? `, ${session.guests} guests` : ""}</span>
                      <span className="tbl__meta">
                        {session ? <span className="measured">{timeOf(session.opened_at)}</span> : reservation ? <span className="measured">{timeOf(reservation.starts_at)}</span> : <span />}
                      </span>
                    </button>
                  );
                })}
              </div>
              <aside className="panel" aria-label="Selected table">
                {!sel ? (
                  <div className="state"><h3>Pick a table</h3><p className="small">Tap once for details, twice to take or edit the order.</p></div>
                ) : (
                  <div className="stack" style={{ padding: "var(--space-md)" }}>
                    <div className="spread"><h2>Table {sel.table.number}</h2><Chip tone={sel.state === "occupied" ? "amber" : sel.state === "reserved" ? "ok" : "neutral"}>{label[sel.state as State]}</Chip></div>
                    <dl className="stack small" style={{ gap: "var(--space-xs)", margin: 0 }}>
                      <div className="spread"><dt className="muted">Seats</dt><dd style={{ margin: 0 }}>{sel.table.seats}</dd></div>
                      <div className="spread"><dt className="muted">Seated since</dt><dd style={{ margin: 0 }} className="measured">{timeOf(sel.session?.opened_at)}</dd></div>
                      {sel.reservation && <div className="spread"><dt className="muted">Booked</dt><dd style={{ margin: 0 }}>{sel.reservation.name}, {sel.reservation.guests} at {timeOf(sel.reservation.starts_at)}</dd></div>}
                    </dl>
                    <Notice>{message}</Notice>
                    <div className="stack" style={{ gap: "var(--space-xs)" }}>
                      <Button variant="primary" block onClick={() => nav(`/floor/${sel.table.id}`)}>{sel.state === "occupied" ? "Open order" : "Take an order"}</Button>
                      {sel.state !== "occupied" && sel.state !== "cleaning" && <Button block onClick={() => seat.mutate({ params: { path: { table_id: sel.table.id } }, body: {} })}>Seat guests</Button>}
                      {sel.session && <Button block onClick={() => openBill.mutate({ params: { path: { session_id: sel.session!.id } } })}>Go to billing</Button>}
                      {sel.session && (
                        <label className="small">Move guests to
                          <select className="input" value="" onChange={(e) => e.target.value && move.mutate({ params: { path: { session_id: sel.session!.id } }, body: { table_id: e.target.value } })}>
                            <option value="">Choose a free table</option>
                            {f.tables.filter((x) => x.state === "free").map((x) => <option key={x.table.id} value={x.table.id}>Table {x.table.number}</option>)}
                          </select>
                        </label>
                      )}
                      {sel.session && <Button block onClick={() => { if (window.confirm("Close this table without a bill? Use this only when nothing was ordered.")) closeSession.mutate({ params: { path: { session_id: sel.session!.id } } }); }}>Close without billing</Button>}
                      {sel.state === "cleaning" && <Button block onClick={() => clean.mutate({ params: { path: { table_id: sel.table.id } } })}>Mark clean</Button>}
                    </div>
                  </div>
                )}
              </aside>
            </div>
          </>
        );
      }}
    </Async>
  );
}

