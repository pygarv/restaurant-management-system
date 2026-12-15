import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { rupees } from "@rms/api";
import { Async, Button, Field, LinkButton, Notice } from "@rms/ui";
import { $api, errorMessage, fetchClient, refresh } from "../api";

function Rewards({ onDone }: { onDone: () => void }) {
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(true);
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"phone" | "otp">("phone");
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const set = $api.useMutation("put", "/api/v1/guest/bill/customer", { onError: (e) => setError(errorMessage(e)) });
  const otp = $api.useMutation("post", "/api/v1/guest/customer/otp", { onError: (e) => setError(errorMessage(e)) });
  const verify = $api.useMutation("post", "/api/v1/guest/customer/verify", { onError: (e) => setError(errorMessage(e)) });

  async function submitPhone(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    await set.mutateAsync({ body: { phone, name: name || null, whatsapp_opt_in: consent } });
    const sent = await otp.mutateAsync({});
    setHint(sent.dev_code ? `Test code: ${sent.dev_code}` : "We sent a code on WhatsApp.");
    setStep("otp");
  }
  async function submitCode(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    await verify.mutateAsync({ body: { code } });
    refresh("/guest/bill", "/guest/customer");
    onDone();
  }
  return step === "phone" ? (
    <form className="stack" onSubmit={(e) => void submitPhone(e).catch(() => undefined)} aria-label="Rewards">
      <Field label="Phone number for rewards" type="tel" inputMode="tel" autoComplete="tel" name="phone" placeholder="+91" value={phone} onChange={(e) => setPhone(e.target.value)} help="Optional. Earns points and sends the e-bill on WhatsApp." />
      <Field label="Name" name="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      <label className="consent small ink2"><input type="checkbox" name="consent" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> Send me offers on WhatsApp. Reply STOP any time.</label>
      <Notice>{error}</Notice>
      <Button type="submit" disabled={!phone || set.isPending || otp.isPending}>Send code</Button>
    </form>
  ) : (
    <form className="stack" onSubmit={(e) => void submitCode(e).catch(() => undefined)} aria-label="Verify phone">
      <Field label="Code" name="code" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} help={hint} />
      <Notice>{error}</Notice>
      <Button type="submit" disabled={!code || verify.isPending}>Verify</Button>
    </form>
  );
}

export function Bill() {
  const nav = useNavigate();
  const bill = $api.useQuery("get", "/api/v1/guest/bill", {}, { retry: false });
  const customer = $api.useQuery("get", "/api/v1/guest/customer", {}, { retry: false });
  const [tip, setTip] = useState(0);
  const [offer, setOffer] = useState("");
  const [error, setError] = useState("");
  const [asked, setAsked] = useState(false);

  const ask = $api.useMutation("post", "/api/v1/guest/requests", { onSuccess: () => setAsked(true), onError: (e) => setError(errorMessage(e)) });
  const apply = $api.useMutation("post", "/api/v1/guest/bill/offer", { onSuccess: () => { setOffer(""); setError(""); refresh("/guest/bill"); }, onError: (e) => setError(errorMessage(e)) });
  const pay = $api.useMutation("post", "/api/v1/guest/bill/pay", {
    onSuccess: async (p) => {
      if (p.checkout_url?.startsWith("/pay/sandbox/")) {
        const { error: e } = await fetchClient.POST("/api/v1/guest/payments/{payment_id}/sandbox-pay", { params: { path: { payment_id: p.payment_id } } });
        if (e) return setError(errorMessage(e));
      } else if (p.checkout_url) {
        window.location.href = p.checkout_url;
        return;
      }
      refresh("/guest/bill");
      nav("/feedback");
    },
    onError: (e) => setError(errorMessage(e)),
  });

  if (bill.isError) {
    return (
      <main className="guest__main">
        <h1>Your bill</h1>
        <p className="muted">There is no bill at this table yet. Order something first, or ask the waiter.</p>
        <div className="row"><LinkButton to="/menu" variant="primary">Open the menu</LinkButton><Button onClick={() => void bill.refetch()}>Check again</Button></div>
      </main>
    );
  }
  return (
    <main className="guest__main">
      <h1>Your bill</h1>
      <Async query={bill}>
        {(b) => (
          <>
            <section className="panel" aria-label="Bill">
              <div className="panel__body">
                {b.items.filter((l) => !l.voided).map((l) => <div key={l.id} className="bill-line"><span><span className="measured">{l.quantity}</span> {l.name}</span><span className="measured">{rupees(l.gross)}</span></div>)}
                {b.discounts.map((d) => <div key={d.id} className="bill-line"><span>{d.reason || d.kind}</span><span className="measured">-{rupees(d.amount)}</span></div>)}
                {b.service_charge > 0 && <div className="bill-line"><span>Service charge</span><span className="measured">{rupees(b.service_charge)}</span></div>}
                <div className="bill-line"><span>GST</span><span className="measured">{rupees(b.cgst + b.sgst)}</span></div>
                <div className="bill-line bill-line--total"><span>{b.status === "paid" ? "Paid" : "To pay"}</span><span className="measured">{rupees(b.status === "paid" ? b.total : b.balance)}</span></div>
              </div>
            </section>
            {b.status === "open" && (
              <section className="stack" aria-label="Ask for the bill">
                <p className="muted">The bill is not final yet. Ask the waiter to bring it and you can pay here.</p>
                <Button disabled={ask.isPending || asked} onClick={() => ask.mutate({ body: { kind: "bill" } })}>{asked ? "Asked. On the way." : "Ask for the bill"}</Button>
              </section>
            )}
            {b.status === "issued" && (
              <>
                <section className="stack" aria-label="Offer code">
                  <div className="row">
                    <Field label="Offer code" name="offer" value={offer} onChange={(e) => setOffer(e.target.value.toUpperCase())} />
                    <Button disabled={!offer || apply.isPending} onClick={() => apply.mutate({ body: { code: offer } })}>Apply</Button>
                  </div>
                </section>
                <div className="choice" role="group" aria-label="Tip">
                  {[0, 2000, 5000, 10000].map((t) => <button key={t} type="button" aria-pressed={tip === t} onClick={() => setTip(t)}>{t === 0 ? "No tip" : rupees(t)}</button>)}
                </div>
                {customer.data?.verified ? (
                  <p className="small muted">Rewards on for {customer.data.name ?? customer.data.phone}. {customer.data.points ? `${customer.data.points} points.` : ""}</p>
                ) : (
                  <Rewards onDone={() => undefined} />
                )}
                <Notice>{error}</Notice>
                <div className="guest__cta">
                  <Button variant="primary" size="lg" block disabled={pay.isPending} onClick={() => pay.mutate({ body: { tip } })}>{pay.isPending ? "Paying" : `Pay ${rupees(b.balance + tip)}`}</Button>
                </div>
              </>
            )}
            {b.status === "paid" && <LinkButton to="/feedback" variant="primary">Leave feedback</LinkButton>}
          </>
        )}
      </Async>
    </main>
  );
}
