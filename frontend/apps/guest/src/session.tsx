import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { menu, type OrderStatus } from "@rms/data";

export interface CartLine { itemId: string; qty: number; note?: string }

interface Session {
  table: number;
  cart: CartLine[];
  setQty: (itemId: string, qty: number) => void;
  setNote: (itemId: string, note: string) => void;
  cartTotal: number;
  placed: { lines: CartLine[]; status: OrderStatus; id: string }[];
  placeOrder: () => string;
  advance: () => void;
  clear: () => void;
}

const Ctx = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [cart, setCart] = useState<CartLine[]>([]);
  const [placed, setPlaced] = useState<Session["placed"]>([]);

  const setQty = (itemId: string, qty: number) =>
    setCart((c) => {
      const rest = c.filter((l) => l.itemId !== itemId);
      const prev = c.find((l) => l.itemId === itemId);
      return qty <= 0 ? rest : [...rest, { itemId, qty, note: prev?.note }];
    });
  const setNote = (itemId: string, note: string) => setCart((c) => c.map((l) => (l.itemId === itemId ? { ...l, note } : l)));

  const cartTotal = useMemo(() => cart.reduce((sum, l) => sum + menu.find((m) => m.id === l.itemId)!.price * l.qty, 0), [cart]);

  const placeOrder = () => {
    const id = `o${1042 + placed.length}`;
    setPlaced((p) => [...p, { id, lines: cart, status: "placed" }]);
    setCart([]);
    return id;
  };

  const steps: OrderStatus[] = ["placed", "preparing", "ready", "served"];
  const advance = () =>
    setPlaced((p) => p.map((o) => ({ ...o, status: steps[Math.min(steps.indexOf(o.status) + 1, steps.length - 1)] })));

  const value: Session = { table: 7, cart, setQty, setNote, cartTotal, placed, placeOrder, advance, clear: () => setPlaced([]) };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): Session {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession outside provider");
  return s;
}
