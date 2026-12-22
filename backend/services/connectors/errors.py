"""The one error the connector engine raises."""
from typing import Optional


class ConnectorError(Exception):
    """A send, test or listing that did not work, worded for the user.

    ``status`` is the HTTP status Grimoire answers with. A failure on the other
    service's side is never passed through as its own status: a 401 from a
    virtual tabletop must not read, to Grimoire's own frontend, as the user's
    Grimoire session having ended.
    """

    def __init__(
        self,
        message: str,
        status: int = 400,
        retry_after: Optional[int] = None,
        remote_status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retry_after = retry_after
        # The other service's own status, when it answered: a 404 there means
        # the copy an earlier send made is gone.
        self.remote_status = remote_status
        # Set by the engine: whether the failing step was the first, and
        # whether it addressed the copy an earlier send made.
        self.first_step = False
        self.names_remote = False
