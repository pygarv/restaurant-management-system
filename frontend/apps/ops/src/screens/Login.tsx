import { useState } from "react";
import { Delete } from "lucide-react";
import { Button, Field, GlassFilter, Notice, ThemeToggle } from "@rms/ui";
import { deviceToken, staffAuth, type StaffSession } from "@rms/api";
import { errorMessage, fetchClient } from "../api";

interface LoginResult {
  access_token: string;
  refresh_token: string;
  role: string;
  permissions: string[];
  outlets: { id: string; code: string; name: string }[];
  user: { id: string; name: string };
}

function save(r: LoginResult) {
  const session: StaffSession = {
    access: r.access_token,
    refresh: r.refresh_token,
    role: r.role,
    permissions: r.permissions,
    outlets: r.outlets.map(({ id, code, name }) => ({ id, code, name })),
    outletId: r.outlets[0]?.id ?? "",
    user: { id: r.user.id, name: r.user.name },
  };
  staffAuth.set(session);
}

function PasswordForm({ onError }: { onError: (m: string) => void }) {
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    const { data, error } = await fetchClient.POST("/api/v1/auth/login", {
      body: { identifier: String(form.get("identifier")), password: String(form.get("password")) },
    });
    setBusy(false);
    if (data) save(data as LoginResult);
    else onError(errorMessage(error));
  };
  return (
    <form className="stack" style={{ width: "min(360px, 100%)" }} onSubmit={submit}>
      <Field label="Email or phone" name="identifier" autoComplete="username" required />
      <Field label="Password" name="password" type="password" autoComplete="current-password" required />
      <Button type="submit" variant="primary" block disabled={busy}>{busy ? "Signing in" : "Sign in"}</Button>
    </form>
  );
}

function PinPad({ token, onError }: { token: string; onError: (m: string) => void }) {
  const [users, setUsers] = useState<{ id: string; name: string }[] | null>(null);
  const [who, setWho] = useState<string | null>(null);
  const [pin, setPin] = useState("");

  const load = async () => {
    const r = await fetch("/api/v1/auth/device-users", { headers: { "X-Device-Token": token } });
    if (!r.ok) return onError("This tablet is not registered. Ask the owner for a new device token.");
    setUsers((await r.json()) as { id: string; name: string }[]);
  };
  if (users === null) {
    return <Button variant="primary" onClick={() => void load()}>Choose your name</Button>;
  }
  if (!who) {
    return (
      <div className="stack" role="group" aria-label="Staff">
        {users.map((u) => <Button key={u.id} block onClick={() => setWho(u.id)}>{u.name}</Button>)}
      </div>
    );
  }
  const press = async (d: string) => {
    const next = (pin + d).slice(0, 6);
    setPin(next);
    if (next.length >= 4 && d !== "") {
      const r = await fetch("/api/v1/auth/pin-login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Device-Token": token },
        body: JSON.stringify({ user_id: who, pin: next }),
      });
      if (r.ok) save((await r.json()) as LoginResult);
      else if (next.length === 6) {
        setPin("");
        onError("That PIN did not match.");
      }
    }
  };
  return (
    <div className="stack" style={{ alignItems: "center" }}>
      <div className="pin-dots" aria-label={`${pin.length} digits entered`} role="status">
        {[0, 1, 2, 3].map((i) => <span key={i} data-filled={i < pin.length} />)}
      </div>
      <div className="pin" role="group" aria-label="Keypad">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => <button key={d} type="button" onClick={() => void press(d)}>{d}</button>)}
        <button type="button" onClick={() => setPin("")} aria-label="Clear">C</button>
        <button type="button" onClick={() => void press("0")}>0</button>
        <button type="button" onClick={() => setPin(pin.slice(0, -1))} aria-label="Delete"><Delete aria-hidden="true" style={{ margin: "auto" }} /></button>
      </div>
    </div>
  );
}

export function Login() {
  const device = deviceToken.use();
  const [mode, setMode] = useState<"password" | "pin">(device ? "pin" : "password");
  const [message, setMessage] = useState("");
  return (
    <main className="center">
      <GlassFilter />
      <ThemeToggle className="login__theme" />
      <div className="login lg stack">
        <div className="brand"><span className="brand__mark" aria-hidden="true" /><span>Restaurant<small>Staff sign in</small></span></div>
        <h1>{mode === "pin" ? "Enter your PIN" : "Sign in"}</h1>
        <Notice>{message}</Notice>
        {mode === "password" ? <PasswordForm onError={setMessage} /> : device && <PinPad token={device} onError={setMessage} />}
        {mode === "password" ? (
          <form className="row" onSubmit={(e) => { e.preventDefault(); const t = String(new FormData(e.currentTarget).get("token") ?? "").trim(); if (t) { deviceToken.set(t); setMode("pin"); } }}>
            <Field label="Tablet token (for PIN sign in)" name="token" />
            <Button type="submit" size="sm">Use PIN</Button>
          </form>
        ) : (
          <Button variant="ghost" size="sm" onClick={() => setMode("password")}>Sign in with password instead</Button>
        )}
      </div>
    </main>
  );
}
