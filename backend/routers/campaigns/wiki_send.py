"""Sending a wiki page to another service, as a handout, through a connector add-on."""
from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ...auth import CurrentUser, require_not_guest
from ...config import get_db
from ...models import WikiPage
from ...services.connectors import SendItem
from .._connector_send import ConnectorSendRequest, run_send
from ._helpers import get_campaign_or_404, strip_gm_secrets
from ._wiki_helpers import can_view_page


def send_wiki_page(
    campaign_id: str,
    page_id: str,
    connector_id: str,
    data: ConnectorSendRequest,
    current_user: CurrentUser = Depends(require_not_guest),
    db: Session = Depends(get_db),
):
    """Send a page's markdown to another service as a handout.

    A handout is for the players, so ``||GM secrets||`` are removed whoever
    sends it - the GM included.
    """
    c = get_campaign_or_404(db, campaign_id)
    page = db.query(WikiPage).filter_by(id=page_id, campaign_id=campaign_id).first()
    if not page:
        raise HTTPException(404, "Page not found")
    if not can_view_page(page, c, current_user, db):
        raise HTTPException(403, "Not authorised to view this page")
    item = SendItem(
        kind="handout",
        item_id=page.id,
        fields={
            "name": page.title or "Handout",
            "markdown": strip_gm_secrets(page.body or ""),
            "campaign": c.name or "",
        },
    )
    return run_send(db, current_user, connector_id, item, data)
