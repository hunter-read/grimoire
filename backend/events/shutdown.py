"""Closing the event streams when the server stops.

uvicorn waits for every open response to finish before it exits, and an event
stream never does, so one open page would hold up each restart until Docker lost
patience and killed the process - a scan's clean-up included. The lifespan's own
shutdown is too late to help: it runs after that wait. So the streams are closed
as uvicorn's ``Server.shutdown`` begins.
"""
import functools
import logging
from typing import Any

from .hub import hub

logger = logging.getLogger("grimoire.events")

_MARK = "_grimoire_closes_streams"


def close_streams_on_shutdown() -> bool:
    """Make uvicorn close the event streams first. Returns whether it now does."""
    hub.reopen()
    try:
        from uvicorn.server import Server
    except ImportError:
        return False
    stock = getattr(Server, "shutdown", None)
    if stock is None:
        logger.debug("uvicorn has no Server.shutdown; open pages may delay a restart.")
        return False
    if getattr(stock, _MARK, False):
        return True

    @functools.wraps(stock)
    async def shutdown(self: Any, *args: Any, **kwargs: Any) -> None:
        hub.close()
        await stock(self, *args, **kwargs)

    setattr(shutdown, _MARK, True)
    Server.shutdown = shutdown  # type: ignore[method-assign]  # see module docstring
    return True
