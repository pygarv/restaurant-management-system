import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

export interface CartLine {
  key: string;
  itemId: string;
  variantId?: string;
  optionIds: string[];
  name: string;
  unitPrice: number;
  qty: number;
  note?: string;
}

interface Cart {
  lines: CartLine[];
  count: number;
  total: number;
  add: (line: Omit<CartLine, "key" | "qty">, qty?: number) => void;
  setQty: (key: string, qty: number) => void;
  setNote: (key: string, note: string) => void;
  clear: () => void;
}

const Ctx = createContext<Cart | null>(null);
const keyOf = (l: Pick<CartLine, "itemId" | "variantId" | "optionIds">) => [l.itemId, l.variantId ?? "", [...l.optionIds].sort().join(",")].join("/");

export function CartProvider({ children }: { children: ReactNode }) {
  const [lines, setLines] = useState<CartLine[]>([]);
  const value = useMemo<Cart>(
    () => ({
      lines,
      count: lines.reduce((n, l) => n + l.qty, 0),
      total: lines.reduce((s, l) => s + l.unitPrice * l.qty, 0),
      add: (line, qty = 1) =>
        setLines((all) => {
          const key = keyOf(line);
          return all.some((l) => l.key === key) ? all.map((l) => (l.key === key ? { ...l, qty: l.qty + qty } : l)) : [...all, { ...line, key, qty }];
        }),
      setQty: (key, qty) => setLines((all) => (qty <= 0 ? all.filter((l) => l.key !== key) : all.map((l) => (l.key === key ? { ...l, qty } : l)))),
      setNote: (key, note) => setLines((all) => all.map((l) => (l.key === key ? { ...l, note } : l))),
      clear: () => setLines([]),
    }),
    [lines],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useCart(): Cart {
  const c = useContext(Ctx);
  if (!c) throw new Error("useCart outside CartProvider");
  return c;
}
