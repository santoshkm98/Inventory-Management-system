"""Who may do what, straight from SPEC section 1.

Routes check this on the server. Hiding a button is never the only protection.
Production may cancel only its own requests; that ownership check lives with the request service.
"""

from __future__ import annotations

ALL_ROLES = ("admin", "purchase_manager", "store_manager", "production", "procurement",
             "viewer", "engineer", "quality")

ACTIONS: dict[str, frozenset[str]] = {
    "view": frozenset(ALL_ROLES),
    "raise_request": frozenset({"store_manager", "production", "procurement"}),
    "cancel_request": frozenset({"store_manager", "procurement", "production"}),
    "manage_batches": frozenset({"admin", "production"}),
    "create_batch_from_order": frozenset({"admin", "production"}),
    "close_order": frozenset({"admin", "store_manager"}),
    "adjust_stock": frozenset({"admin", "store_manager"}),
    "enter_opening_stock": frozenset({"admin", "store_manager"}),
    "edit_min_level": frozenset({"admin", "store_manager"}),
    "edit_bom": frozenset({"admin", "store_manager"}),
    "record_price": frozenset({"store_manager", "procurement"}),
    "approve_request": frozenset({"purchase_manager"}),
    "draft_quotation": frozenset({"procurement"}),
    "view_suppliers": frozenset({"admin", "purchase_manager", "store_manager", "procurement",
                                "production"}),
    # purchasing (SPEC section 6): admin oversees and acts on none of it
    "manage_rfq": frozenset({"procurement"}),
    "dispatch_order": frozenset({"store_manager"}),
    "set_budget": frozenset({"purchase_manager"}),
    "import_history": frozenset({"admin", "store_manager"}),
    "verify_need": frozenset({"procurement", "purchase_manager"}),
    "approve_award": frozenset({"purchase_manager"}),
    "receive_goods": frozenset({"store_manager"}),
    "view_prices": frozenset({"admin", "purchase_manager", "procurement", "store_manager"}),
    "use_agents": frozenset({"purchase_manager", "procurement"}),
    "view_agent_runs": frozenset({"admin", "purchase_manager", "procurement"}),
    "manage_users": frozenset({"admin"}),
    "manage_automation": frozenset({"admin"}),
    "change_due_date": frozenset({"production", "store_manager"}),
    # alternative parts: Engineering keeps the specifications; it and Quality each approve
    "manage_specs": frozenset({"engineer"}),
    "approve_engineering": frozenset({"engineer"}),
    "approve_quality": frozenset({"quality"}),
    "use_alternative": frozenset({"procurement", "production"}),
    "view_market": frozenset({"admin", "purchase_manager", "procurement", "store_manager"}),
    "manage_market": frozenset({"purchase_manager", "procurement"}),
}


def can(role: str, action: str) -> bool:
    return role in ACTIONS[action]


def actions_for(role: str) -> list[str]:
    return [action for action, roles in ACTIONS.items() if role in roles]
