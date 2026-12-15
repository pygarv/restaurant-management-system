import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { tables, rupees, type TableState } from "@rms/data";
import { PageHead, Segmented, Button, Chip } from "@rms/ui";

const label: Record<TableState, string> = { free: "Free", occupied: "Seated", bill: "Bill asked", cleaning: "Cleaning", reserved: "Reserved" };

export function Floor() {
  const [section, setSection] = useState<"All" | "Hall" | "Rooftop">("All");
  const [selected, setSelected] = useState<string | null>(null);
  const nav = useNavigate();
  const shown = tables.filter((t) => section === "All" || t.section === section);
  const sel = tables.find((t) => t.id === selected);
  return (
    <>
      <PageHead title="Floor" sub={<>{tables.filter((t) => t.state === "occupied" || t.state === "bill").length} tables seated, 2 requests open.</>} actions={<Segmented label="Section" value={section} onChange={setSection} options={[{ value: "All", label: "All" }, { value: "Hall", label: "Hall" }, { value: "Rooftop", label: "Rooftop" }]} />} />
      <div className="grid grid--side">
        <div className="floor" role="group" aria-label="Tables">
          {shown.map((t) => (
            <button key={t.id} type="button" className={`tbl tbl--${t.state}`} aria-pressed={selected === t.id} onClick={() => setSelected(t.id)} onDoubleClick={() => nav(`/floor/${t.number}`)}>
              <span className="spread"><span className="tbl__num">{t.number}</span><span className="xs muted">{t.seats} seats</span></span>
              <span className="small ink2">{label[t.state]}{t.guests ? `, ${t.guests} guests` : ""}</span>
              <span className="tbl__meta">
                {t.openSince ? <span className="measured">{t.openSince}</span> : <span />}
                {t.total !== undefined && <span className="measured">{rupees(t.total)}</span>}
              </span>
            </button>
          ))}
        </div>
        <aside className="panel" aria-label="Selected table">
          {!sel ? (
            <div className="state"><h3>Pick a table</h3><p className="small">Tap once for details, twice to take or edit the order.</p></div>
          ) : (
            <div className="stack" style={{ padding: "var(--space-md)" }}>
              <div className="spread"><h2>Table {sel.number}</h2><Chip tone={sel.state === "occupied" ? "amber" : sel.state === "bill" ? "cool" : sel.state === "reserved" ? "ok" : "neutral"}>{label[sel.state]}</Chip></div>
              <dl className="stack small" style={{ gap: "var(--space-xs)", margin: 0 }}>
                <div className="spread"><dt className="muted">Section</dt><dd style={{ margin: 0 }}>{sel.section}</dd></div>
                <div className="spread"><dt className="muted">Seated since</dt><dd style={{ margin: 0 }} className="measured">{sel.openSince ?? "n/a"}</dd></div>
                <div className="spread"><dt className="muted">Running total</dt><dd style={{ margin: 0 }} className="measured">{sel.total !== undefined ? rupees(sel.total) : "n/a"}</dd></div>
              </dl>
              <div className="stack" style={{ gap: "var(--space-xs)" }}>
                <Button variant="primary" block onClick={() => nav(`/floor/${sel.number}`)}>{sel.state === "free" ? "Seat guests and order" : "Open order"}</Button>
                {(sel.state === "occupied" || sel.state === "bill") && <Button block onClick={() => nav("/billing")}>Go to billing</Button>}
                {sel.state === "cleaning" && <Button block>Mark free</Button>}
                <Button variant="ghost" block>Move or merge</Button>
              </div>
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
