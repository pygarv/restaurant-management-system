import { useEffect, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { guestAuth } from "@rms/api";
import { ErrorState, LinkButton, Skeleton } from "@rms/ui";
import { errorMessage, fetchClient } from "../api";

/** Opens the table's session from the QR link, then goes to the menu. */
export function Join() {
  const { qr } = useParams();
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  useEffect(() => {
    let live = true;
    void fetchClient.POST("/api/v1/guest/session", { body: { qr_token: qr ?? "" } }).then(({ data, error: e }) => {
      if (!live) return;
      if (data) {
        guestAuth.set({ token: data.token, sessionId: data.session_id, outlet: data.outlet, table: { id: data.table.id, number: data.table.number } });
        setDone(true);
      } else setError(errorMessage(e));
    });
    return () => { live = false; };
  }, [qr]);
  if (done) return <Navigate to="/menu" replace />;
  if (error) return <main className="guest__main"><ErrorState title="This table link did not work" body={error} /><LinkButton to="/reserve">Book a table instead</LinkButton></main>;
  return <main className="guest__main"><Skeleton lines={3} /></main>;
}

export function Welcome() {
  const session = guestAuth.use();
  if (!session) {
    return (
      <main className="guest__main welcome">
        <div className="stack">
          <h1>Scan the QR code on your table.</h1>
          <p className="lead muted">It opens the menu for your table. No app to install.</p>
        </div>
        <LinkButton to="/reserve" block>Book a table</LinkButton>
      </main>
    );
  }
  return (
    <main className="guest__main welcome">
      <div className="brand" style={{ padding: 0 }}>
        <span className="brand__mark" aria-hidden="true" />
        <span>{session.outlet.name}<small>Table {session.table.number}</small></span>
      </div>
      <div className="stack">
        <h1>Table {session.table.number}. Order from here.</h1>
        <p className="lead muted">Browse the menu, order whenever you like, and pay when you are done.</p>
      </div>
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <LinkButton to="/menu" variant="primary" size="lg" block>See the menu</LinkButton>
        <LinkButton to="/order" block>Your orders</LinkButton>
        <LinkButton to="/loyalty" variant="ghost" block>Rewards and wallet</LinkButton>
      </div>
    </main>
  );
}
