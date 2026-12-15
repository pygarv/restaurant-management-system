import { Routes, Route, Navigate, useLocation } from "react-router-dom";
import { LayoutGrid, ChefHat, Receipt, CalendarClock, Gauge, UtensilsCrossed, Package, Users, Contact, MessageSquare, Settings as Cog, BarChart3 } from "lucide-react";
import { Shell, type NavItem } from "@rms/ui";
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
import { SettingsScreen } from "./screens/Settings";

const nav: NavItem[] = [
  { to: "/dashboard", label: "Today", icon: Gauge, group: "" },
  { to: "/floor", label: "Floor", icon: LayoutGrid, group: "Service" },
  { to: "/kitchen", label: "Kitchen", icon: ChefHat, group: "Service" },
  { to: "/billing", label: "Billing", icon: Receipt, group: "Service" },
  { to: "/reservations", label: "Reservations", icon: CalendarClock, group: "Service" },
  { to: "/menu", label: "Menu", icon: UtensilsCrossed, group: "Manage" },
  { to: "/inventory", label: "Inventory", icon: Package, group: "Manage" },
  { to: "/staff", label: "Staff", icon: Users, group: "Manage" },
  { to: "/customers", label: "Customers", icon: Contact, group: "Grow" },
  { to: "/campaigns", label: "Campaigns", icon: MessageSquare, group: "Grow" },
  { to: "/reports", label: "Reports", icon: BarChart3, group: "Grow" },
  { to: "/settings", label: "Settings", icon: Cog, group: "Grow" },
];

export function App() {
  const { pathname } = useLocation();
  if (pathname === "/login") return <Login />;
  if (pathname === "/kitchen") return <Kitchen />;
  return (
    <Shell items={nav} user="Kavita Rao" role="Manager">
      <Routes>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/floor" element={<Floor />} />
        <Route path="/floor/:table" element={<TableOrder />} />
        <Route path="/billing" element={<Billing />} />
        <Route path="/reservations" element={<Reservations />} />
        <Route path="/menu" element={<MenuAdmin />} />
        <Route path="/inventory" element={<Inventory />} />
        <Route path="/staff" element={<StaffScreen />} />
        <Route path="/customers" element={<Customers />} />
        <Route path="/campaigns" element={<Campaigns />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/settings" element={<SettingsScreen />} />
      </Routes>
    </Shell>
  );
}
