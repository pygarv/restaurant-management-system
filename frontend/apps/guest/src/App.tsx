import { Routes, Route, Link, useLocation } from "react-router-dom";
import { ShoppingBag } from "lucide-react";
import { SessionProvider, useSession } from "./session";
import { Welcome } from "./screens/Welcome";
import { Menu } from "./screens/Menu";
import { Cart } from "./screens/Cart";
import { Track } from "./screens/Track";
import { Bill } from "./screens/Bill";
import { Feedback } from "./screens/Feedback";
import { Loyalty } from "./screens/Loyalty";
import { Reserve } from "./screens/Reserve";

function Bar() {
  const { table, cart } = useSession();
  const count = cart.reduce((n, l) => n + l.qty, 0);
  const { pathname } = useLocation();
  if (pathname === "/") return null;
  return (
    <header className="guest__bar">
      <Link to="/" className="brand" aria-label="Tadka House home">
        <span className="brand__mark" aria-hidden="true" />
        <span>Tadka House<small>Table {table}</small></span>
      </Link>
      <Link to="/cart" className="btn btn--sm" aria-label={`Cart, ${count} items`}>
        <ShoppingBag aria-hidden="true" />
        <span className="measured">{count}</span>
      </Link>
    </header>
  );
}

export function App() {
  return (
    <SessionProvider>
      <div className="guest">
        <Bar />
        <Routes>
          <Route path="/" element={<Welcome />} />
          <Route path="/menu" element={<Menu />} />
          <Route path="/cart" element={<Cart />} />
          <Route path="/order/:id" element={<Track />} />
          <Route path="/bill" element={<Bill />} />
          <Route path="/feedback" element={<Feedback />} />
          <Route path="/loyalty" element={<Loyalty />} />
          <Route path="/reserve" element={<Reserve />} />
        </Routes>
      </div>
    </SessionProvider>
  );
}
