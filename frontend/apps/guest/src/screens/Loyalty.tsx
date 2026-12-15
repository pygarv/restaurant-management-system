import { rupees } from "@rms/api";
import { Async, LinkButton, Stat } from "@rms/ui";
import { $api } from "../api";

export function Loyalty() {
  const me = $api.useQuery("get", "/api/v1/guest/customer", {}, { retry: false });
  return (
    <main className="guest__main">
      <h1>Rewards and wallet</h1>
      <Async query={me}>
        {(c) => (
          <>
            <p className="muted">{c.name ? `${c.name}, ` : ""}{c.tier ? `you are ${c.tier}.` : "thanks for dining with us."}</p>
            <div className="readings">
              <Stat label="Points" value={String(c.points ?? 0)} />
              <Stat label="Worth" value={rupees(c.points_value ?? 0)} />
              <Stat label="Wallet" value={rupees(c.wallet ?? 0)} />
            </div>
          </>
        )}
      </Async>
      <p className="small muted">Share your phone number at billing to start earning.</p>
      <div className="row">
        <LinkButton to="/menu" variant="primary">Order</LinkButton>
        <LinkButton to="/reserve">Book a table</LinkButton>
      </div>
    </main>
  );
}
