import { useState } from "react";
import { staff, rupees } from "@rms/data";
import { PageHead, Panel, Button, Chip, Tabs, Stat } from "@rms/ui";

const tone = { "on shift": "ok", late: "amber", off: "neutral", leave: "cool" } as const;

export function StaffScreen() {
  const [tab, setTab] = useState<"today" | "roster" | "leave" | "payroll">("today");
  return (
    <>
      <PageHead title="Staff" sub="6 on the roster tonight, 5 clocked in." actions={<><Button>Clock in or out</Button><Button variant="primary">Add staff</Button></>} />
      <Panel>
        <Tabs label="Staff views" value={tab} onChange={setTab} tabs={[{ value: "today", label: "Today" }, { value: "roster", label: "Roster" }, { value: "leave", label: "Leave" }, { value: "payroll", label: "Payroll" }]} />
        {tab === "today" && (
          <table className="table">
            <thead><tr><th>Name</th><th>Role</th><th>Shift</th><th>Clocked in</th><th>Status</th><th className="num">Sales tonight</th></tr></thead>
            <tbody>
              {staff.map((s) => (
                <tr key={s.id}>
                  <td>{s.name}</td><td className="muted">{s.role}</td><td className="measured">{s.shift}</td>
                  <td className="measured instrument">{s.clockedIn ?? "n/a"}</td>
                  <td><Chip tone={tone[s.status]}>{s.status}</Chip></td>
                  <td className="num">{s.role === "Waiter" ? rupees(s.id === "s1" ? 1840000 : 1210000) : "n/a"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "roster" && (
          <table className="table">
            <thead><tr><th>Name</th><th>Mon</th><th>Tue</th><th>Wed</th><th>Thu</th><th>Fri</th><th>Sat</th><th>Sun</th></tr></thead>
            <tbody>
              {staff.map((s, i) => (
                <tr key={s.id}><td>{s.name}</td>{[0, 1, 2, 3, 4, 5, 6].map((d) => <td key={d} className="measured muted">{(d + i) % 7 === 2 ? "off" : s.shift.split(" to ")[0]}</td>)}</tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "leave" && (
          <table className="table">
            <thead><tr><th>Name</th><th>Type</th><th>Dates</th><th className="num">Days</th><th>Status</th><th></th></tr></thead>
            <tbody>
              <tr><td>Imran Sheikh</td><td>Sick</td><td className="measured">16 to 17 Dec</td><td className="num">2</td><td><Chip tone="ok">Approved</Chip></td><td></td></tr>
              <tr><td>Priya Nair</td><td>Casual</td><td className="measured">24 to 26 Dec</td><td className="num">3</td><td><Chip tone="amber">Pending</Chip></td><td className="row"><Button size="sm" variant="primary">Approve</Button><Button size="sm" variant="ghost">Decline</Button></td></tr>
            </tbody>
          </table>
        )}
        {tab === "payroll" && (
          <div className="panel__body stack">
            <div className="readings">
              <Stat label="November payroll" value={rupees(28400000)} />
              <Stat label="Overtime" value="46" unit="hours" />
              <Stat label="Tips pooled" value={rupees(1860000)} />
              <Stat label="Advances open" value={rupees(1200000)} />
            </div>
            <div className="row"><Button variant="primary">Run December payroll</Button><Button>Export for accountant</Button></div>
          </div>
        )}
      </Panel>
    </>
  );
}
