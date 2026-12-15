import { Routes, Route, Navigate, useLocation } from "react-router-dom";
import { LayoutGrid, ChefHat, Receipt, CalendarClock, Gauge, UtensilsCrossed, Package, Users, Contact, MessageSquare, Settings as Cog, BarChart3, QrCode, Wrench } from "lucide-react";
import { Shell, type NavItem } from "@rms/ui";
import { can, staffAuth, useRealtime } from "@rms/api";
import { queryClient } from "./api";
import { Login } from "./screens/Login";
import { Dashboard } from "./screens/Dashboard";
import { Floor } from "./screens/Floor";
import { TableOrder } from "./screens/TableOrder";
import { Kitchen } from "./screens/Kitchen";
import { Billing } from "./screens/Billing";
import { Reservations } from "./screens/Reservations";
import { MenuAdmin } from "./screens/MenuAdmin";
import { Inventory } from "./screens/Inventory";
import { StaffScreen } from "./screens/Staff";
import { Customers } from "./screens/Customers";
import { Campaigns } from "./screens/Campaigns";
import { Reports } from "./screens/Reports";
import { QrSheet } from "./screens/QrSheet";
import { Setup } from "./screens/Setup";
import { SettingsScreen } from "./screens/Settings";

const nav: (NavItem & { needs: string })[] = [
  { to: "/dashboard", label: "Today", icon: Gauge, group: "", needs: "reports.read" },
  { to: "/floor", label: "Floor", icon: LayoutGrid, group: "Service", needs: "floor.read" },
  { to: "/kitchen", label: "Kitchen", icon: ChefHat, group: "Service", needs: "kitchen.read" },
  { to: "/billing", label: "Billing", icon: Receipt, group: "Service", needs: "billing.read" },
  { to: "/reservations", label: "Reservations", icon: CalendarClock, group: "Service", needs: "reservations.read" },
  { to: "/qr", label: "QR codes", icon: QrCode, group: "Manage", needs: "floor.manage" },
  { to: "/menu", label: "Menu", icon: UtensilsCrossed, group: "Manage", needs: "catalog.read" },
  { to: "/inventory", label: "Inventory", icon: Package, group: "Manage", needs: "inventory.read" },
  { to: "/staff", label: "Staff", icon: Users, group: "Manage", needs: "staff.read" },
  { to: "/customers", label: "Customers", icon: Contact, group: "Grow", needs: "customers.read" },
  { to: "/campaigns", label: "Campaigns", icon: MessageSquare, group: "Grow", needs: "campaigns.read" },
  { to: "/reports", label: "Reports", icon: BarChart3, group: "Grow", needs: "reports.read" },
  { to: "/setup", label: "Setup", icon: Wrench, group: "Grow", needs: "floor.manage" },
  { to: "/settings", label: "Settings", icon: Cog, group: "Grow", needs: "settings.write" },
];

export function App() {
  const { pathname } = useLocation();
  const session = staffAuth.use();
  useRealtime(
    queryClient,
    session?.access ?? null,
    session ? ["kitchen", "floor", "requests", "orders", "billing", "alerts", "reservations"].map((t) => `outlet:${session.outletId}:${t}`) : [],
  );
  if (!session) return pathname === "/login" ? <Login /> : <Navigate to="/login" replace />;
  if (pathname === "/login") return <Navigate to="/floor" replace />;
  if (pathname === "/kitchen") return <Kitchen />;
  const outlet = session.outlets.find((o) => o.id === session.outletId);
  const items = nav.filter((n) => can(session, n.needs));
  return (
    <Shell items={items} user={session.user.name} role={session.role} outletName={outlet?.name ?? ""} onSignOut={() => staffAuth.set(null)}>
      <Routes>
        <Route path="/" element={<Navigate to={items[0]?.to ?? "/floor"} replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/floor" element={<Floor />} />
        <Route path="/floor/:table" element={<TableOrder />} />
        <Route path="/billing" element={<Billing />} />
        <Route path="/reservations" element={<Reservations />} />
        <Route path="/qr" element={<QrSheet />} />
        <Route path="/menu" element={<MenuAdmin />} />
        <Route path="/inventory" element={<Inventory />} />
        <Route path="/staff" element={<StaffScreen />} />
        <Route path="/customers" element={<Customers />} />
        <Route path="/campaigns" element={<Campaigns />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/setup" element={<Setup />} />
        <Route path="/settings" element={<SettingsScreen />} />
      </Routes>
    </Shell>
  );
}
