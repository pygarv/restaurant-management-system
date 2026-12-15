import { rupees } from "@rms/data";
import { LinkButton, Stat } from "@rms/ui";

export function Loyalty() {
  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>Anita, you are Gold.</h1>
        <p className="muted">Points on every rupee. Wallet top-ups earn 10% extra.</p>
      </div>
      <div className="readings">
        <Stat label="Points" value="2,640" />
        <Stat label="Wallet" value={rupees(120000)} />
        <Stat label="Visits" value="14" />
      </div>
      <section className="panel" aria-label="Recent activity">
        <header className="panel__head"><h2>Recent</h2></header>
        <table className="table">
          <tbody>
            <tr><td><span className="measured instrument">12 Dec</span></td><td>Dinner, table 9</td><td className="num person">+213</td></tr>
            <tr><td><span className="measured instrument">02 Dec</span></td><td>Wallet top-up</td><td className="num">{rupees(110000)}</td></tr>
            <tr><td><span className="measured instrument">28 Nov</span></td><td>Birthday dessert, redeemed</td><td className="num">0</td></tr>
          </tbody>
        </table>
      </section>
      <div className="row">
        <LinkButton to="/menu" variant="primary">Order</LinkButton>
        <LinkButton to="/reserve">Book a table</LinkButton>
      </div>
    </main>
  );
}
