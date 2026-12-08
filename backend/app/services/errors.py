"""Errors the services raise. Routes turn them into HTTP answers."""

from __future__ import annotations


class ItemNotFound(Exception):
    pass


class StockWouldGoNegative(Exception):
    pass


class ProductNotFound(Exception):
    pass


class RequestNotFound(Exception):
    pass


class InvalidTransition(Exception):
    """The request is not in a status that allows this step. The message says why."""


class NotOwnRequest(Exception):
    """Production may cancel only the requests it raised itself."""


class OrderNotFound(Exception):
    pass


class BatchNotFound(Exception):
    pass


class BatchBlocked(Exception):
    """A batch cannot start because some items are short. Carries what is missing."""

    def __init__(self, short_items):
        super().__init__(f"{len(short_items)} items are short.")
        self.short_items = short_items


class ScrapError(Exception):
    """Scrap that cannot be recorded. The message says why."""


class BomError(Exception):
    """A change to a bill of materials that is not allowed. The message says why."""


class ProposalNotFound(Exception):
    pass


class StaleProposal(Exception):
    """Stock or requests changed since the proposal was made. It has been recalculated."""
