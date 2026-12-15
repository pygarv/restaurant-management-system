import { Routes, Route, Link, useLocation } from "react-router-dom";
import { ShoppingBag } from "lucide-react";
import { guestAuth, useRealtime } from "@rms/api";
import { CartProvider, useCart } from "./cart";
import { queryClient } from "./api";
import { Welcome, Join } from "./screens/Welcome";
import { Menu } from "./screens/Menu";
import { Cart } from "./screens/Cart";
import { Track } from "./screens/Track";
import { Bill } from "./screens/Bill";
import { Feedback } from "./screens/Feedback";
import { Loyalty } from "./screens/Loyalty";
import { Reserve } from "./screens/Reserve";

function Bar() {
  const session = guestAuth.use();
  const { count } = useCart();
  const { pathname } = useLocation();
  if (pathname === "/" || !session) return null;
  return (
    <header className="guest__bar">
      <Link to="/" className="brand" aria-label="Home">
        <span className="brand__mark" aria-hidden="true" />
        <span>{session.outlet.name}<small>Table {session.table.number}</small></span>
      </Link>
      <Link to="/cart" className="btn btn--sm" aria-label={`Cart, ${count} items`}>
        <ShoppingBag aria-hidden="true" />
        <span className="measured">{count}</span>
      </Link>
    </header>
  );
}

export function App() {
  const session = guestAuth.use();
  useRealtime(queryClient, session?.token ?? null, session ? [`session:${session.sessionId}`] : []);
  return (
    <CartProvider>
      <div className="guest">
        <Bar />
        <Routes>
          <Route path="/" element={<Welcome />} />
          <Route path="/t/:qr" element={<Join />} />
          <Route path="/menu" element={<Menu />} />
          <Route path="/cart" element={<Cart />} />
          <Route path="/order" element={<Track />} />
          <Route path="/bill" element={<Bill />} />
          <Route path="/feedback" element={<Feedback />} />
          <Route path="/loyalty" element={<Loyalty />} />
          <Route path="/reserve" element={<Reserve />} />
        </Routes>
      </div>
    </CartProvider>
  );
}
