"""Campaign routes: the campaigns themselves, resource search, members and guests.

Registered on the package's router by ``register`` (and
``register_eligible_members``); see ``__init__.py`` for the order.
"""

from fastapi import APIRouter

from ... import api_keys

from .core import (
    list_campaigns,
    create_campaign,
    get_campaign,
    open_campaign,
    update_campaign,
    delete_campaign,
    convert_campaign_to_group,
    set_campaign_archived,
    list_invites,
    admin_list_user_campaigns,
)
from .members import (
    invite_member,
    set_member_role,
    transfer_campaign,
    update_member_status,
    remove_member,
    eligible_members,
)
from .resource_search import (
    search_resources_global,
    suggested_resources,
)
from .guests import (
    create_guest,
    list_guests,
    regenerate_guest_code,
    remove_guest,
    guest_share_template,
)
from ._response_schemas import (
    AdminCampaignOut,
    CampaignInviteOut,
    CampaignOut,
    EligibleMemberOut,
    GuestOut,
    GuestShareTemplateOut,
    MemberInviteOut,
    MemberStatusOut,
    ResourceSearchHit,
    SuggestedResourceOut,
)


def register(router: APIRouter) -> None:
    """Admin view, campaign CRUD, pending invites, resource search, members and guests."""
    # --- Admin-only campaign management ---
    router.add_api_route(
        "/admin/by-user/{user_id}",
        admin_list_user_campaigns,
        methods=["GET"],
        summary="Admin: list campaigns owned by a user (read-only, minimal fields)",
        response_model=list[AdminCampaignOut],
    )

    # --- Campaign CRUD ---
    router.add_api_route(
        "",
        list_campaigns,
        methods=["GET"],
        summary="List campaigns for the current user",
        response_model=list[CampaignOut],
    )
    router.add_api_route(
        "",
        create_campaign,
        methods=["POST"],
        summary="Create a campaign",
        status_code=201,
        response_model=CampaignOut,
    )

    # --- Pending invites (must be before /{campaign_id} to avoid routing conflict) ---
    router.add_api_route(
        "/invites",
        list_invites,
        methods=["GET"],
        summary="List the current user's pending campaign invitations",
        response_model=list[CampaignInviteOut],
    )

    router.add_api_route(
        "/{campaign_id}",
        get_campaign,
        methods=["GET"],
        summary="Get a campaign",
        response_model=CampaignOut,
    )
    router.add_api_route(
        "/{campaign_id}",
        update_campaign,
        methods=["PATCH"],
        summary="Update a campaign",
        response_model=CampaignOut,
    )
    router.add_api_route(
        "/{campaign_id}",
        delete_campaign,
        methods=["DELETE"],
        summary="Delete a campaign",
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/convert-to-group",
        convert_campaign_to_group,
        methods=["POST"],
        summary="Convert a personal campaign into a GM-run group campaign",
        response_model=CampaignOut,
    )
    router.add_api_route(
        "/{campaign_id}/open",
        open_campaign,
        methods=["POST"],
        summary="Record that you opened a campaign",
        description=(
            "Sets the campaign's `last_accessed_at`, which the campaigns list is "
            "sorted by. Works on an archived or locked campaign too."
        ),
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/archive",
        set_campaign_archived,
        methods=["PUT"],
        summary="Archive or unarchive a campaign",
        response_model=CampaignOut,
    )

    router.add_api_route(
        "/{campaign_id}/transfer",
        transfer_campaign,
        methods=["POST"],
        summary="Hand a campaign to one of its members",
        response_model=CampaignOut,
    )

    # --- Resource search (must be before /{campaign_id} to avoid routing conflict) ---
    router.add_api_route(
        "/resources/search",
        search_resources_global,
        methods=["GET"],
        summary="Search books, maps, and tokens by name",
        response_model=list[ResourceSearchHit],
    )
    router.add_api_route(
        "/resources/suggested/{system_id}",
        suggested_resources,
        methods=["GET"],
        summary="Suggested resources (system books) for the create wizard",
        response_model=list[SuggestedResourceOut],
    )

    # --- Members ---
    router.add_api_route(
        "/{campaign_id}/invite",
        invite_member,
        methods=["POST"],
        summary="Invite someone to a GM campaign, as a player or a GM",
        status_code=201,
        response_model=MemberInviteOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{user_id}",
        update_member_status,
        methods=["PATCH"],
        summary="Accept or decline an invitation",
        response_model=MemberStatusOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{user_id}",
        remove_member,
        methods=["DELETE"],
        summary="Remove a member",
        status_code=204,
    )

    router.add_api_route(
        "/{campaign_id}/members/{user_id}/role",
        set_member_role,
        methods=["PUT"],
        summary="Make a member a GM, or a player again",
        response_model=MemberInviteOut,
    )

    # --- Guests (code-based, GM-managed) ---
    router.add_api_route(
        "/{campaign_id}/guests",
        create_guest,
        methods=["POST"],
        summary="Create a guest invite code for a GM campaign",
        status_code=201,
        response_model=GuestOut,
        # Guest invite codes are logins: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/{campaign_id}/guests",
        list_guests,
        methods=["GET"],
        summary="List a campaign's guests and their invite codes",
        response_model=list[GuestOut],
        # Guest invite codes are logins: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/{campaign_id}/guests/{member_id}/regenerate",
        regenerate_guest_code,
        methods=["POST"],
        summary="Regenerate a guest's invite code",
        response_model=GuestOut,
        # Guest invite codes are logins: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/{campaign_id}/guests/{member_id}/share-template",
        guest_share_template,
        methods=["GET"],
        summary="Get share text and links for a guest invite code",
        response_model=GuestShareTemplateOut,
        # Guest invite codes are logins: session only, never a key.
        openapi_extra=api_keys.EXCLUDED,
    )
    router.add_api_route(
        "/{campaign_id}/guests/{member_id}",
        remove_guest,
        methods=["DELETE"],
        summary="Remove a guest (deletes the guest account)",
        status_code=204,
    )


def register_eligible_members(router: APIRouter) -> None:
    """Users a campaign's GMs can invite."""
    # --- Eligible members ---
    router.add_api_route(
        "/{campaign_id}/eligible-members",
        eligible_members,
        methods=["GET"],
        summary="List users that can be invited",
        response_model=list[EligibleMemberOut],
    )
