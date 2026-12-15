// Mock data for the prototype. Shapes mirror the planned API so screens can
// switch to live data without rewriting.

export type Money = number; // paise

export interface MenuItem {
  id: string;
  category: string;
  name: string;
  description: string;
  price: Money;
  veg: boolean;
  available: boolean;
  tags: string[];
}

export const categories = ["Starters", "Mains", "Breads", "Rice", "Desserts", "Drinks"] as const;

export const menu: MenuItem[] = [
  { id: "m1", category: "Starters", name: "Paneer tikka", description: "Smoked in the tandoor, mint chutney", price: 32000, veg: true, available: true, tags: ["tandoor"] },
  { id: "m2", category: "Starters", name: "Galouti kebab", description: "Lucknow style, ulte tawa parantha", price: 42000, veg: false, available: true, tags: ["signature"] },
  { id: "m3", category: "Starters", name: "Dahi ke kebab", description: "Hung curd, cashew, saffron", price: 30000, veg: true, available: true, tags: [] },
  { id: "m4", category: "Starters", name: "Amritsari fish", description: "Ajwain batter, carom, lemon", price: 44000, veg: false, available: false, tags: [] },
  { id: "m5", category: "Mains", name: "Butter chicken", description: "Tomato, cream, kasuri methi", price: 48000, veg: false, available: true, tags: ["signature"] },
  { id: "m6", category: "Mains", name: "Dal makhani", description: "Slow cooked overnight", price: 36000, veg: true, available: true, tags: ["signature"] },
  { id: "m7", category: "Mains", name: "Paneer lababdar", description: "Onion tomato gravy, cream", price: 38000, veg: true, available: true, tags: [] },
  { id: "m8", category: "Mains", name: "Mutton rogan josh", description: "Kashmiri chillies, fennel", price: 56000, veg: false, available: true, tags: [] },
  { id: "m9", category: "Breads", name: "Butter naan", description: "", price: 7000, veg: true, available: true, tags: [] },
  { id: "m10", category: "Breads", name: "Garlic naan", description: "", price: 8000, veg: true, available: true, tags: [] },
  { id: "m11", category: "Breads", name: "Laccha parantha", description: "", price: 8000, veg: true, available: true, tags: [] },
  { id: "m12", category: "Rice", name: "Chicken dum biryani", description: "Sealed and slow cooked, raita", price: 46000, veg: false, available: true, tags: ["biryani"] },
  { id: "m13", category: "Rice", name: "Subz biryani", description: "Seasonal vegetables, raita", price: 38000, veg: true, available: true, tags: ["biryani"] },
  { id: "m14", category: "Rice", name: "Jeera rice", description: "", price: 18000, veg: true, available: true, tags: [] },
  { id: "m15", category: "Desserts", name: "Gulab jamun", description: "Two pieces, warm", price: 16000, veg: true, available: true, tags: [] },
  { id: "m16", category: "Desserts", name: "Kulfi falooda", description: "Malai kulfi, rose, vermicelli", price: 22000, veg: true, available: true, tags: [] },
  { id: "m17", category: "Drinks", name: "Masala chaas", description: "", price: 9000, veg: true, available: true, tags: [] },
  { id: "m18", category: "Drinks", name: "Fresh lime soda", description: "Sweet, salted or mixed", price: 11000, veg: true, available: true, tags: [] },
];

export type TableState = "free" | "occupied" | "bill" | "cleaning" | "reserved";

export interface Table {
  id: string;
  number: number;
  section: string;
  seats: number;
  state: TableState;
  guests?: number;
  openSince?: string;
  total?: Money;
}

export const tables: Table[] = [
  { id: "t1", number: 1, section: "Hall", seats: 2, state: "occupied", guests: 2, openSince: "19:40", total: 128000 },
  { id: "t2", number: 2, section: "Hall", seats: 4, state: "free" },
  { id: "t3", number: 3, section: "Hall", seats: 4, state: "bill", guests: 3, openSince: "19:05", total: 214000 },
  { id: "t4", number: 4, section: "Hall", seats: 6, state: "occupied", guests: 5, openSince: "20:10", total: 96000 },
  { id: "t5", number: 5, section: "Hall", seats: 2, state: "cleaning" },
  { id: "t6", number: 6, section: "Hall", seats: 4, state: "reserved" },
  { id: "t7", number: 7, section: "Hall", seats: 4, state: "occupied", guests: 4, openSince: "20:25", total: 62000 },
  { id: "t8", number: 8, section: "Hall", seats: 2, state: "free" },
  { id: "t9", number: 9, section: "Rooftop", seats: 4, state: "occupied", guests: 2, openSince: "19:55", total: 173000 },
  { id: "t10", number: 10, section: "Rooftop", seats: 6, state: "free" },
  { id: "t11", number: 11, section: "Rooftop", seats: 4, state: "free" },
  { id: "t12", number: 12, section: "Rooftop", seats: 8, state: "reserved" },
];

export type OrderStatus = "placed" | "preparing" | "ready" | "served" | "billed" | "paid";

export interface OrderLine { itemId: string; qty: number; note?: string }

export interface Order {
  id: string;
  table: number;
  placedAt: string;
  minutesAgo: number;
  status: OrderStatus;
  station: "Tandoor" | "Curry" | "Bar";
  lines: OrderLine[];
}

export const orders: Order[] = [
  { id: "o1041", table: 7, placedAt: "20:26", minutesAgo: 2, status: "placed", station: "Curry", lines: [{ itemId: "m5", qty: 1 }, { itemId: "m6", qty: 1 }, { itemId: "m9", qty: 4, note: "no butter on two" }] },
  { id: "o1040", table: 4, placedAt: "20:21", minutesAgo: 7, status: "preparing", station: "Tandoor", lines: [{ itemId: "m1", qty: 2 }, { itemId: "m2", qty: 1 }] },
  { id: "o1039", table: 9, placedAt: "20:14", minutesAgo: 14, status: "preparing", station: "Curry", lines: [{ itemId: "m12", qty: 2, note: "less spicy" }, { itemId: "m17", qty: 2 }] },
  { id: "o1038", table: 1, placedAt: "20:08", minutesAgo: 20, status: "ready", station: "Curry", lines: [{ itemId: "m7", qty: 1 }, { itemId: "m10", qty: 2 }] },
  { id: "o1037", table: 3, placedAt: "19:48", minutesAgo: 40, status: "served", station: "Curry", lines: [{ itemId: "m8", qty: 1 }, { itemId: "m11", qty: 3 }, { itemId: "m15", qty: 2 }] },
];

export interface Reservation { id: string; name: string; phone: string; time: string; guests: number; table?: number; status: "confirmed" | "seated" | "no-show" | "cancelled" }

export const reservations: Reservation[] = [
  { id: "r1", name: "Anita Mehra", phone: "+91 98••• ••412", time: "20:30", guests: 4, table: 6, status: "confirmed" },
  { id: "r2", name: "Rohit Bansal", phone: "+91 99••• ••087", time: "21:00", guests: 8, table: 12, status: "confirmed" },
  { id: "r3", name: "Farah Khan", phone: "+91 97••• ••230", time: "19:30", guests: 2, table: 9, status: "seated" },
  { id: "r4", name: "Dev Malhotra", phone: "+91 96••• ••551", time: "19:00", guests: 3, status: "no-show" },
];

export interface Staff { id: string; name: string; role: "Waiter" | "Cashier" | "Kitchen" | "Manager"; shift: string; clockedIn?: string; status: "on shift" | "off" | "late" | "leave" }

export const staff: Staff[] = [
  { id: "s1", name: "Rakesh Yadav", role: "Waiter", shift: "17:00 to 23:30", clockedIn: "16:52", status: "on shift" },
  { id: "s2", name: "Priya Nair", role: "Waiter", shift: "17:00 to 23:30", clockedIn: "17:14", status: "late" },
  { id: "s3", name: "Suresh Kumar", role: "Kitchen", shift: "16:00 to 23:00", clockedIn: "15:58", status: "on shift" },
  { id: "s4", name: "Meena Joshi", role: "Cashier", shift: "17:00 to 00:00", clockedIn: "16:55", status: "on shift" },
  { id: "s5", name: "Imran Sheikh", role: "Kitchen", shift: "16:00 to 23:00", status: "leave" },
  { id: "s6", name: "Kavita Rao", role: "Manager", shift: "12:00 to 23:00", clockedIn: "11:50", status: "on shift" },
];

export interface Ingredient { id: string; name: string; unit: string; stock: number; reorderAt: number; usedToday: number; costPerUnit: Money }

export const ingredients: Ingredient[] = [
  { id: "i1", name: "Paneer", unit: "kg", stock: 4.2, reorderAt: 5, usedToday: 3.1, costPerUnit: 38000 },
  { id: "i2", name: "Chicken, curry cut", unit: "kg", stock: 11.5, reorderAt: 6, usedToday: 6.8, costPerUnit: 24000 },
  { id: "i3", name: "Mutton", unit: "kg", stock: 2.1, reorderAt: 3, usedToday: 2.4, costPerUnit: 72000 },
  { id: "i4", name: "Basmati rice", unit: "kg", stock: 26, reorderAt: 10, usedToday: 5.5, costPerUnit: 12000 },
  { id: "i5", name: "Butter", unit: "kg", stock: 3.4, reorderAt: 2, usedToday: 1.2, costPerUnit: 52000 },
  { id: "i6", name: "Cream", unit: "l", stock: 6, reorderAt: 4, usedToday: 2.5, costPerUnit: 26000 },
  { id: "i7", name: "Urad dal", unit: "kg", stock: 9, reorderAt: 4, usedToday: 1.8, costPerUnit: 14000 },
  { id: "i8", name: "Atta", unit: "kg", stock: 18, reorderAt: 8, usedToday: 4.2, costPerUnit: 5000 },
];

export interface Customer { id: string; name: string; phone: string; visits: number; lastVisit: string; spend: Money; favourite: string; tier: "Regular" | "Silver" | "Gold"; consent: boolean; points: number }

export const customers: Customer[] = [
  { id: "c1", name: "Anita Mehra", phone: "+91 98••• ••412", visits: 14, lastVisit: "3 days ago", spend: 2640000, favourite: "Butter chicken", tier: "Gold", consent: true, points: 2640 },
  { id: "c2", name: "Rohit Bansal", phone: "+91 99••• ••087", visits: 6, lastVisit: "41 days ago", spend: 1180000, favourite: "Chicken dum biryani", tier: "Silver", consent: true, points: 1180 },
  { id: "c3", name: "Farah Khan", phone: "+91 97••• ••230", visits: 2, lastVisit: "today", spend: 213000, favourite: "Dal makhani", tier: "Regular", consent: true, points: 213 },
  { id: "c4", name: "Unknown", phone: "+91 90••• ••119", visits: 1, lastVisit: "62 days ago", spend: 96000, favourite: "Paneer tikka", tier: "Regular", consent: false, points: 0 },
  { id: "c5", name: "Sameer Gupta", phone: "+91 98••• ••776", visits: 9, lastVisit: "12 days ago", spend: 1920000, favourite: "Mutton rogan josh", tier: "Silver", consent: true, points: 1920 },
];

export interface Campaign {
  id: string;
  name: string;
  trigger: string;
  audience: string;
  size: number;
  offer: string;
  message: string;
  status: "proposed" | "approved" | "running" | "done";
  sent?: number;
  redeemed?: number;
  revenue?: Money;
  cost?: Money;
}

export const campaigns: Campaign[] = [
  { id: "k1", name: "Win back, 30 days quiet", trigger: "No visit in 30 days", audience: "Lapsed, consented", size: 184, offer: "15% off mains, valid 10 days", message: "Hi {name}, it has been a while. Your {favourite} is waiting. Show code {code} for 15% off mains until {expiry}.", status: "proposed" },
  { id: "k2", name: "Biryani Thursday", trigger: "Slow weekday", audience: "Ordered biryani before", size: 312, offer: "Free raita and chaas with any biryani", message: "{name}, Thursday is biryani night. Any biryani comes with raita and chaas on us. Code {code}.", status: "proposed" },
  { id: "k3", name: "Birthday this week", trigger: "Birthday in 7 days", audience: "Birthday on file", size: 9, offer: "Dessert on the house", message: "Happy birthday week, {name}. Dessert is on us when you visit. Code {code}.", status: "running", sent: 9, redeemed: 2, revenue: 384000, cost: 720 },
  { id: "k4", name: "Diwali dinner", trigger: "Occasion", audience: "All consented", size: 1320, offer: "Festive thali at 599", message: "Celebrate Diwali with us. Festive thali at 599 this weekend. Reserve with code {code}.", status: "done", sent: 1320, redeemed: 96, revenue: 7420000, cost: 105600 },
];

export const todaySummary = {
  sales: 8462000,
  orders: 143,
  covers: 318,
  avgPrepMinutes: 11.4,
  occupancy: 7,
  tablesTotal: 12,
  lowStock: 2,
  rating: 4.6,
  hourly: [4, 9, 22, 31, 28, 19, 30],
};

export function rupees(paise: Money): string {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(paise / 100);
}

export function itemById(id: string): MenuItem {
  const item = menu.find((m) => m.id === id);
  if (!item) throw new Error(`unknown item ${id}`);
  return item;
}
