"""Permission catalogue and the default roles."""

from __future__ import annotations

from collections.abc import Iterable

PERMISSIONS: dict[str, str] = {
    "catalog.read": "View the menu",
    "catalog.write": "Edit categories, items and prices",
    "catalog.availability": "Mark dishes sold out or available",
    "floor.read": "View tables and the floor",
    "floor.write": "Seat guests, move and merge tables",
    "floor.manage": "Edit sections, tables and QR codes",
    "reservations.read": "View reservations",
    "reservations.write": "Create and change reservations",
    "orders.read": "View orders",
    "orders.write": "Take and change orders",
    "orders.cancel": "Cancel order items",
    "kitchen.read": "View the kitchen board",
    "kitchen.write": "Move tickets through the kitchen",
    "billing.read": "View bills and payments",
    "billing.write": "Create bills and take payments",
    "billing.discount": "Apply discounts",
    "billing.refund": "Refund payments",
    "billing.void": "Void items on issued bills",
    "billing.dayclose": "Close the business day",
    "staff.read": "View staff",
    "staff.write": "Manage staff accounts, roles and shifts",
    "attendance.manage": "Edit attendance records",
    "leave.approve": "Approve or decline leave",
    "payroll.read": "View payroll",
    "payroll.write": "Run payroll",
    "inventory.read": "View stock and recipes",
    "inventory.write": "Record purchases, wastage, counts and recipes",
    "customers.read": "View customers",
    "customers.view_phone": "See full customer phone numbers",
    "customers.write": "Edit customers, loyalty and wallet",
    "campaigns.read": "View campaigns",
    "campaigns.write": "Edit segments, templates and campaigns",
    "campaigns.approve": "Approve campaigns and journeys",
    "reports.read": "View reports",
    "settings.write": "Change settings, flags and outlets",
    "devices.manage": "Register devices",
    "print.manage": "Manage print jobs",
}

_ALL = ["*"]

DEFAULT_ROLES: dict[str, tuple[str, list[str]]] = {
    "owner": ("Full access", _ALL),
    "manager": (
        "Runs the floor and the back office",
        [p for p in PERMISSIONS if p not in {"payroll.write", "devices.manage"}],
    ),
    "cashier": (
        "Billing and the counter",
        [
            "catalog.read",
            "catalog.availability",
            "floor.read",
            "floor.write",
            "reservations.read",
            "reservations.write",
            "orders.read",
            "orders.write",
            "billing.read",
            "billing.write",
            "billing.discount",
            "billing.dayclose",
            "customers.read",
            "customers.write",
            "print.manage",
        ],
    ),
    "waiter": (
        "Takes orders and serves tables",
        [
            "catalog.read",
            "floor.read",
            "floor.write",
            "reservations.read",
            "reservations.write",
            "orders.read",
            "orders.write",
            "kitchen.read",
            "billing.read",
        ],
    ),
    "kitchen": (
        "Prepares orders",
        ["catalog.read", "catalog.availability", "orders.read", "kitchen.read", "kitchen.write"],
    ),
}


def has_permission(granted: Iterable[str], required: str) -> bool:
    """True if any granted permission covers the required one. Supports '*' and 'area.*'."""
    for perm in granted:
        if perm == "*" or perm == required:
            return True
        if perm.endswith(".*") and required.startswith(perm[:-1]):
            return True
    return False
