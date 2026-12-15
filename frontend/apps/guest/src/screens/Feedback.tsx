import { useState } from "react";
import { Star } from "lucide-react";
import { Button, LinkButton } from "@rms/ui";

export function Feedback() {
  const [stars, setStars] = useState(0);
  return (
    <main className="guest__main">
      <div className="stack" style={{ gap: "var(--space-xs)" }}>
        <h1>How was your meal?</h1>
        <p className="muted">One tap. A comment if you have a minute.</p>
      </div>
      <form className="stack" data-endpoint="" onSubmit={(e) => e.preventDefault()}>
        <div className="stars" role="radiogroup" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" role="radio" aria-checked={stars === n} aria-pressed={n <= stars} aria-label={`${n} star${n > 1 ? "s" : ""}`} onClick={() => setStars(n)}>
              <Star aria-hidden="true" fill={n <= stars ? "currentColor" : "none"} />
            </button>
          ))}
        </div>
        {stars > 0 && stars <= 3 && <p className="small ink2" role="status">Sorry about that. The manager will come over.</p>}
        <textarea className="textarea" name="comment" aria-label="Comment" placeholder="What stood out, good or bad" />
        <Button type="submit" variant="primary" size="lg" block disabled={stars === 0}>Send</Button>
        <LinkButton to="/" variant="ghost" block>Review us on Google</LinkButton>
      </form>
    </main>
  );
}
