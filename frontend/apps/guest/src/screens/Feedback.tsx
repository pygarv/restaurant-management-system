import { useState } from "react";
import { Star } from "lucide-react";
import { Button, LinkButton, Notice } from "@rms/ui";
import { $api, errorMessage } from "../api";

export function Feedback() {
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const send = $api.useMutation("post", "/api/v1/guest/feedback", { onError: (e) => setError(errorMessage(e)) });

  if (send.isSuccess) {
    return (
      <main className="guest__main">
        <h1>Thank you.</h1>
        <p className="muted">{stars <= 3 ? "Sorry we missed the mark. The manager will see this." : "Glad you enjoyed it. See you again soon."}</p>
        <LinkButton to="/loyalty" variant="ghost">See your rewards</LinkButton>
      </main>
    );
  }
  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>How was your meal?</h1>
        <p className="muted">One tap. A comment if you have a minute.</p>
      </div>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); send.mutate({ body: { rating: stars, comment: comment || null } }); }}>
        <div className="stars" role="radiogroup" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" role="radio" aria-checked={stars === n} aria-label={`${n} star${n > 1 ? "s" : ""}`} onClick={() => setStars(n)}>
              <Star aria-hidden="true" fill={n <= stars ? "currentColor" : "none"} />
            </button>
          ))}
        </div>
        <textarea className="textarea" name="comment" aria-label="Comment" placeholder="What stood out, good or bad" value={comment} onChange={(e) => setComment(e.target.value)} />
        <Notice>{error}</Notice>
        <Button type="submit" variant="primary" size="lg" block disabled={stars === 0 || send.isPending}>Send</Button>
      </form>
    </main>
  );
}
