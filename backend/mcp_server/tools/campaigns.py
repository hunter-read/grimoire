"""Campaign tools: what the user is playing, and its wiki.

Session notes are wiki pages too (``page_type`` "session", with a date): the
older per-session note tables are rolled into the wiki on every startup, so the
wiki is the one place a campaign's writing lives.

The campaign handlers check membership, page visibility and GM-only secrets
themselves, so a tool sees exactly what the user would see in the app - a
player never gets a GM-only page or ``||secret||`` text.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ... import api_keys
from ._base import ID_MAX_LENGTH, Tool, ToolContext, fenced, inline, quoted

WIKI_BODY_LIMIT = 30_000
LIST_LIMIT = 100


class ListCampaignsArgs(BaseModel):
    include_archived: bool = Field(False, description="Also list archived campaigns.")


def campaign_rows(ctx: ToolContext, include_archived: bool = False) -> list[dict[str, Any]]:
    from ...routers.campaigns.core import list_campaigns

    rows: list[dict[str, Any]] = list_campaigns(
        include_archived=include_archived, current_user=ctx.user, db=ctx.db
    )
    return rows


def _gm_line(campaign: dict[str, Any]) -> str:
    """Who runs it: "GM: Ana" or "GMs: Ana, Ben"."""
    names = [inline(gm["display_name"]) for gm in campaign["gms"]]
    return f"GM{'s' if len(names) > 1 else ''}: {', '.join(names)}"


def list_campaigns(args: ListCampaignsArgs, ctx: ToolContext) -> str:
    rows = campaign_rows(ctx, args.include_archived)
    if not rows:
        return "The user has no campaigns."
    lines = [f"Campaigns ({len(rows)}):"]
    for c in rows:
        role = "runs it" if c["viewer_is_gm"] else _gm_line(c)
        if c.get("invitation_status") == "invited":
            role += ", invitation not yet accepted"
        system = inline(c["system_display_name"]) if c["system_display_name"] else ""
        bits = [b for b in (system, role) if b]
        if c.get("next_session"):
            bits.append(f"next session {c['next_session']}")
        lines.append(f"- {inline(c['name'])} ({'; '.join(bits)}) [campaign_id: {c['id']}]")
    return "\n".join(lines)


class CampaignArgs(BaseModel):
    campaign_id: str = Field(max_length=ID_MAX_LENGTH, description="The campaign's id, from list_campaigns.")


def describe_campaign(ctx: ToolContext, campaign_id: str) -> str:
    """A campaign's overview and wiki outline. Shared with the resource."""
    from ...routers.campaigns.core import get_campaign
    from ...routers.campaigns.wiki import list_pages

    c = get_campaign(campaign_id=campaign_id, current_user=ctx.user, db=ctx.db)
    lines = [f"# {inline(c['name'])}", f"campaign_id: {c['id']}"]
    if c["system_display_name"]:
        lines.append(f"System: {inline(c['system_display_name'])}")
    lines.append(_gm_line(c))
    if c.get("next_session"):
        lines.append(f"Next session: {c['next_session']}")
    if c["description"]:
        lines += ["", "The description, as written:", fenced(c["description"].strip(), 3000)]

    players = [
        m for m in c.get("members", []) if m["role"] != "gm" and m["status"] == "accepted"
    ]
    if players:
        lines += ["", "Players:"]
        for m in players:
            who = inline(m.get("display_name") or m.get("username") or "?")
            role = f" playing {inline(m['character_name'])}" if m.get("character_name") else ""
            lines.append(f"- {who}{role}")

    pages = list_pages(
        campaign_id=campaign_id,
        mine=False,
        include_hidden=False,
        current_user=ctx.user,
        db=ctx.db,
    )
    if pages:
        tree = _page_tree(pages)
        lines += ["", f"Wiki pages ({len(pages)}), as nested in the wiki:"]
        lines += tree[:LIST_LIMIT]
        if len(tree) > LIST_LIMIT:
            lines.append(f"[{len(tree) - LIST_LIMIT} more not listed - use search_campaign_wiki]")
    return "\n".join(lines)


def _page_line(page: dict[str, Any]) -> str:
    dated = f" (session {inline(page['session_date'])})" if page.get("session_date") else ""
    return f"{inline(page['title'])}{dated} [page_id: {page['id']}]"


def _page_tree(pages: list[dict[str, Any]]) -> list[str]:
    """The pages as an indented outline, children under their parent page."""
    ids = {p["id"] for p in pages}
    children: dict[Any, list[dict[str, Any]]] = {}
    for p in pages:
        # A page under a parent the user can't see is shown at the top level.
        parent = p["parent_id"] if p["parent_id"] in ids else None
        children.setdefault(parent, []).append(p)
    lines: list[str] = []

    def walk(parent: Any, depth: int) -> None:
        for p in children.get(parent, []):
            lines.append(f"{'  ' * depth}- {_page_line(p)}")
            walk(p["id"], depth + 1)

    walk(None, 0)
    return lines


def get_campaign(args: CampaignArgs, ctx: ToolContext) -> str:
    return describe_campaign(ctx, args.campaign_id)


class WikiPageArgs(BaseModel):
    campaign_id: str = Field(max_length=ID_MAX_LENGTH, description="The campaign the page belongs to.")
    page_id: str = Field(max_length=ID_MAX_LENGTH, description="The page's id, from get_campaign.")


def describe_wiki_page(ctx: ToolContext, campaign_id: str, page_id: str) -> str:
    """A wiki page as Markdown. Shared with the resource."""
    from ...routers.campaigns.wiki import get_page

    p = get_page(campaign_id=campaign_id, page_id=page_id, current_user=ctx.user, db=ctx.db)
    lines = [f"# {inline(p['title'])}"]
    if p.get("created_by_name"):
        lines.append(f"Written by {inline(p['created_by_name'])}, updated {p['updated_at']}")
    if p["body"]:
        lines += ["", "The page, as written:", fenced(p["body"], WIKI_BODY_LIMIT)]
    else:
        lines += ["", "(empty page)"]
    if p["backlinks"]:
        lines += ["", "Linked from:"]
        lines += [f"- {inline(b['title'])} [page_id: {b['id']}]" for b in p["backlinks"]]
    return "\n".join(lines)


def read_wiki_page(args: WikiPageArgs, ctx: ToolContext) -> str:
    return describe_wiki_page(ctx, args.campaign_id, args.page_id)


class SearchWikiArgs(BaseModel):
    campaign_id: str = Field(max_length=ID_MAX_LENGTH, description="The campaign whose wiki to search.")
    query: str = Field(
        min_length=1, max_length=200, description="Text to find in page titles and bodies."
    )


def search_campaign_wiki(args: SearchWikiArgs, ctx: ToolContext) -> str:
    from ...routers.campaigns.wiki import search_pages

    found = search_pages(
        campaign_id=args.campaign_id, q=args.query, current_user=ctx.user, db=ctx.db
    )["results"]
    if not found:
        return f"No wiki pages mention {quoted(args.query)}."
    lines = [f"Wiki pages mentioning {quoted(args.query)} ({len(found)}):"]
    for p in found[:LIST_LIMIT]:
        snippet = " ".join((p.get("snippet") or "").split())
        lines.append(f"- {_page_line(p)}" + (f": {quoted(snippet)}" if snippet else ""))
    return "\n".join(lines)


class CreateWikiPageArgs(BaseModel):
    campaign_id: str = Field(max_length=ID_MAX_LENGTH, description="The campaign to add the page to.")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(
        "", max_length=100_000, description="The page in Markdown. [[Page Title]] links pages."
    )


def create_wiki_page(args: CreateWikiPageArgs, ctx: ToolContext) -> str:
    from ...routers.campaigns._schemas import WikiPageCreate
    from ...routers.campaigns.wiki import create_page

    # Always private to the user, and so are the pages its [[links]] create
    # (they take the page's visibility). The user shares it from the wiki.
    page = create_page(
        campaign_id=args.campaign_id,
        data=WikiPageCreate(title=args.title, body=args.body, visibility="gm"),
        current_user=ctx.user,
        db=ctx.db,
    )
    return f"Created wiki page {quoted(inline(page['title']))} [page_id: {page['id']}]."


class GameSessionsArgs(BaseModel):
    campaign_id: str = Field(max_length=ID_MAX_LENGTH, description="The campaign's id, from list_campaigns.")
    past: bool = Field(False, description="List those already played or called off instead.")


def list_game_sessions(args: GameSessionsArgs, ctx: ToolContext) -> str:
    from ...routers.campaigns.game_sessions import list_game_sessions as list_sessions

    found = list_sessions(
        campaign_id=args.campaign_id,
        state="past" if args.past else "open",
        limit=LIST_LIMIT,
        offset=0,
        current_user=ctx.user,
        db=ctx.db,
    )
    if not found["sessions"]:
        return "No sessions played yet." if args.past else "No sessions proposed or scheduled."
    lines = [f"Sessions ({found['total']}):"]
    for s in found["sessions"]:
        lines.append(f"- {inline(s['title'])} ({_session_bits(s)})")
        lines += [
            f"  report: {inline(r['title'])} [page_id: {r['page_id']}]" for r in s["reports"]
        ]
    if found["total"] > LIST_LIMIT:
        lines.append(f"[{found['total'] - LIST_LIMIT} more not listed]")
    return "\n".join(lines)


def _session_bits(session: dict[str, Any]) -> str:
    """A session in a line: "scheduled; 2026-12-29 19:30; GM Ana; players Ben, Cho"."""
    bits = [session["status"]]
    if session["session_date"]:
        bits.append(" ".join(filter(None, (session["session_date"], session["time_local"]))))
    if session["gm"]:
        bits.append(f"GM {inline(session['gm']['name'])}")
    played = session["status"] == "played"
    there = [p for p in session["players"] if (p["attended"] if played else not p["waiting"])]
    if there:
        bits.append(f"players {', '.join(inline(p['name']) for p in there)}")
    return "; ".join(bits)


TOOLS = (
    Tool(
        name="list_campaigns",
        title="List campaigns",
        description=(
            "The campaigns the user runs or plays in, with their game system and next "
            "session date. Start here for anything about the user's own games."
        ),
        arguments=ListCampaignsArgs,
        permission="campaigns",
        level=api_keys.LEVEL_READ,
        run=list_campaigns,
    ),
    Tool(
        name="get_campaign",
        title="Get campaign overview",
        description=(
            "A campaign's description, players and characters, and an outline of its "
            "wiki - NPCs, places, plans and dated session notes. Use it before reading "
            "pages; the session pages show what happened when."
        ),
        arguments=CampaignArgs,
        permission="campaigns",
        level=api_keys.LEVEL_READ,
        run=get_campaign,
    ),
    Tool(
        name="list_game_sessions",
        title="List a campaign's sessions",
        description=(
            "The single sessions of a campaign: those proposed and scheduled with who "
            "signed up, or the past ones with who came and the reports on them. The "
            "next date of a campaign with a regular schedule is in get_campaign."
        ),
        arguments=GameSessionsArgs,
        permission="campaigns",
        level=api_keys.LEVEL_READ,
        run=list_game_sessions,
    ),
    Tool(
        name="read_wiki_page",
        title="Read a campaign wiki page",
        description="One page of a campaign's wiki, such as an NPC or a session's notes, in Markdown.",
        arguments=WikiPageArgs,
        permission="campaigns",
        level=api_keys.LEVEL_READ,
        run=read_wiki_page,
    ),
    Tool(
        name="search_campaign_wiki",
        title="Search a campaign wiki",
        description=(
            "Finds the wiki pages of a campaign that mention a name or phrase, with an "
            "excerpt of each. Use it to find everything written about an NPC, place or "
            "item."
        ),
        arguments=SearchWikiArgs,
        permission="campaigns",
        level=api_keys.LEVEL_READ,
        run=search_campaign_wiki,
    ),
    Tool(
        name="create_wiki_page",
        title="Create a campaign wiki page",
        description=(
            "Adds a new page to a campaign's wiki, private to the user; they can share "
            "it from the wiki themselves. Use it when the user asks you to write "
            "something into their campaign, such as session prep, an NPC or a recap. It "
            "never changes existing pages."
        ),
        arguments=CreateWikiPageArgs,
        permission="campaigns",
        level=api_keys.LEVEL_WRITE,
        run=create_wiki_page,
    ),
)
