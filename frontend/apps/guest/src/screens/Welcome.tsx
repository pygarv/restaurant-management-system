import { LinkButton } from "@rms/ui";
import { useSession } from "../session";

export function Welcome() {
  const { table, placed } = useSession();
  return (
    <main className="guest__main welcome">
      <div className="brand" style={{ padding: 0 }}>
        <span className="brand__mark" aria-hidden="true" />
        <span>Tadka House<small>Connaught Place</small></span>
      </div>
      <div className="stack">
        <h1>Table {table}. Order from here.</h1>
        <p className="lead muted">Browse the menu, order whenever you like, and pay when you are done. No app, no waiting.</p>
      </div>
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <LinkButton to="/menu" variant="primary" size="lg" block>See the menu</LinkButton>
        {placed.length > 0 && <LinkButton to={`/order/${placed[placed.length - 1].id}`} block>Your current order</LinkButton>}
        <LinkButton to="/loyalty" variant="ghost" block>Rewards and wallet</LinkButton>
      </div>
      <p className="muted small">Open 12:00 to 23:30. Kitchen closes 23:00.</p>
    </main>
  );
}
