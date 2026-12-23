"""Who may be told that a campaign's character, note or GM screen changed.

The same people who can open it: these mirror ``readable_filter`` for
characters, ``page_visible`` for notes and, for a GM screen, the GM whose it is.
"""
from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from ..models import Campaign, CampaignMember, WikiPageShare
from ..services.campaigns.access import gm_ids

# Ids in one ``IN (...)``: an import can change thousands of pages at once.
_CHUNK = 500


def chunks(ids: Iterable[str]) -> Iterable[list[str]]:
    wanted = sorted(ids)
    for start in range(0, len(wanted), _CHUNK):
        yield wanted[start : start + _CHUNK]


@dataclass
class Audiences:
    """Audiences for one commit's events, each campaign looked up once."""

    db: Session
    _gms: dict[str, frozenset[str]] = field(default_factory=dict)
    _tables: dict[str, frozenset[str]] = field(default_factory=dict)

    def gms(self, campaign_id: str) -> frozenset[str]:
        """Everyone who runs the campaign."""
        if campaign_id not in self._gms:
            campaign = self.db.query(Campaign).filter_by(id=campaign_id).first()
            self._gms[campaign_id] = gm_ids(self.db, campaign) if campaign else frozenset()
        return self._gms[campaign_id]

    def table(self, campaign_id: str) -> frozenset[str]:
        """Everyone at the campaign's table: its GMs and accepted members."""
        if campaign_id not in self._tables:
            members = self.db.query(CampaignMember.user_id).filter(
                CampaignMember.campaign_id == campaign_id, CampaignMember.status == "accepted"
            )
            self._tables[campaign_id] = self.gms(campaign_id) | {row[0] for row in members}
        return self._tables[campaign_id]

    def character(self, user_id: str, campaign_id: Optional[str]) -> frozenset[str]:
        """The character's player, and the table it is played at."""
        return frozenset({user_id}) | (self.table(campaign_id) if campaign_id else frozenset())

    def shares(self, page_ids: Iterable[str]) -> dict[str, set[str]]:
        """Page id -> the accounts it is shared with."""
        shared: dict[str, set[str]] = {}
        for ids in chunks(page_ids):
            for page_id, user_id in self.db.query(
                WikiPageShare.page_id, WikiPageShare.user_id
            ).filter(WikiPageShare.page_id.in_(ids)):
                shared.setdefault(page_id, set()).add(user_id)
        return shared

    def note(
        self,
        campaign_id: str,
        visibility: Optional[str],
        author_id: Optional[str],
        shared_with: Iterable[str],
    ) -> frozenset[str]:
        """Who reads a note. A GM is told nothing of a note not shared with them."""
        table = self.table(campaign_id)
        if visibility == "group":
            return table
        readers = {author_id} if author_id else set()
        if visibility == "members":
            readers |= set(shared_with)
        elif visibility == "gms":
            readers |= self.gms(campaign_id)
        return table & readers
