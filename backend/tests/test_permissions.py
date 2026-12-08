"""The role table from SPEC section 1, written out in full."""

from __future__ import annotations

import pytest

from app import permissions

ROLES = ("admin", "purchase_manager", "store_manager", "production", "procurement",
         "viewer")

EXPECTED = {
    "view": {"admin", "purchase_manager", "store_manager", "production", "procurement",
             "viewer"},
    "raise_request": {"store_manager", "production", "procurement"},
    "mark_ordered": {"procurement"},
    "mark_received": {"store_manager"},
    "cancel_request": {"store_manager", "procurement", "production"},
    "manage_batches": {"admin", "production"},
    "request_order_shortfall": {"store_manager", "production", "procurement"},
    "create_batch_from_order": {"admin", "production"},
    "close_order": {"admin", "store_manager"},
    "adjust_stock": {"admin", "store_manager"},
    "enter_opening_stock": {"admin", "store_manager"},
    "edit_min_level": {"admin", "store_manager"},
    "edit_bom": {"admin", "store_manager"},
    "record_price": {"store_manager", "procurement"},
    "approve_request": {"purchase_manager"},
    "draft_quotation": {"procurement"},
    "view_suppliers": {"admin", "purchase_manager", "store_manager", "procurement",
                       "production"},
    "manage_rfq": {"procurement"},
    "dispatch_order": {"store_manager"},
    "set_budget": {"purchase_manager"},
    "import_history": {"admin", "store_manager"},
    "verify_need": {"procurement", "purchase_manager"},
    "approve_award": {"purchase_manager"},
    "receive_goods": {"store_manager"},
    "view_prices": {"admin", "purchase_manager", "procurement", "store_manager"},
    "use_agents": {"purchase_manager", "procurement"},
    "view_agent_runs": {"admin", "purchase_manager", "procurement"},
    "manage_users": {"admin"},
}


def test_every_action_in_the_spec_is_defined_and_nothing_extra():
    assert set(permissions.ACTIONS) == set(EXPECTED)


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("role", ROLES)
def test_role_matrix_matches_spec(role, action):
    assert permissions.can(role, action) is (role in EXPECTED[action])


def test_unknown_role_can_do_nothing():
    assert permissions.can("visitor", "view") is False


def test_unknown_action_is_a_programming_error():
    with pytest.raises(KeyError):
        permissions.can("admin", "launch_rockets")


def test_actions_for_lists_what_a_role_may_do():
    assert permissions.actions_for("viewer") == ["view"]
    assert "mark_ordered" not in permissions.actions_for("store_manager")
    assert "mark_received" in permissions.actions_for("store_manager")
    # admin oversees purchasing and acts on none of it
    buying = {"raise_request", "mark_ordered", "mark_received", "cancel_request",
              "request_order_shortfall", "record_price", "approve_request", "draft_quotation",
              "manage_rfq", "dispatch_order", "set_budget",
              "verify_need", "approve_award", "receive_goods", "use_agents"}
    assert set(permissions.actions_for("admin")) == set(EXPECTED) - buying
    assert permissions.actions_for("purchase_manager") == [
        "view", "approve_request", "view_suppliers", "verify_need", "approve_award", "view_prices",
        "use_agents", "view_agent_runs"]
