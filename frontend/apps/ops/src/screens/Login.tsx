import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Delete } from "lucide-react";
import { Button } from "@rms/ui";

export function Login() {
  const [pin, setPin] = useState("");
  const nav = useNavigate();
  const press = (d: string) => {
    const next = (pin + d).slice(0, 4);
    setPin(next);
    if (next.length === 4) setTimeout(() => nav("/floor"), 200);
  };
  return (
    <main className="center">
      <div className="stack" style={{ alignItems: "center", gap: "var(--space-lg)" }}>
        <div className="brand"><span className="brand__mark" aria-hidden="true" /><span>Tadka House<small>Counter tablet</small></span></div>
        <h1>Enter your PIN</h1>
        <div className="pin-dots" aria-label={`${pin.length} of 4 digits`} role="status">
          {[0, 1, 2, 3].map((i) => <span key={i} data-filled={i < pin.length} />)}
        </div>
        <div className="pin" role="group" aria-label="Keypad">
          {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => <button key={d} type="button" onClick={() => press(d)}>{d}</button>)}
          <button type="button" onClick={() => setPin("")} aria-label="Clear">C</button>
          <button type="button" onClick={() => press("0")}>0</button>
          <button type="button" onClick={() => setPin(pin.slice(0, -1))} aria-label="Delete"><Delete aria-hidden="true" style={{ margin: "auto" }} /></button>
        </div>
        <Button variant="ghost" size="sm" onClick={() => nav("/floor")}>Sign in with password instead</Button>
      </div>
    </main>
  );
}
