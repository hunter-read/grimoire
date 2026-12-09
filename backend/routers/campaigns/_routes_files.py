"""Campaign routes for files and resources: the banner, character art, tokens and
sheets, linked resources, campaign file uploads, and resource categories.

Registered on the package's router by ``register`` and ``register_categories``;
see ``__init__.py`` for the order.
"""

from fastapi import APIRouter

from .resources import (
    list_resources,
    add_resource,
    bulk_add_resources,
    update_resource,
    reorder_resources,
    remove_resource,
)
from .owner_token import delete_owner_token, get_owner_token, upload_owner_token
from .token_recipes import get_token_recipe, get_token_recipe_source, update_token_file
from .uploads import (
    upload_banner,
    get_banner,
    delete_banner,
    set_banner_from_source,
    set_banner_focus,
    upload_member_art,
    upload_member_token,
    get_member_token,
    delete_member_token,
    get_member_art,
    delete_member_art,
    upload_member_sheet,
    get_member_sheet,
    delete_member_sheet,
    upload_campaign_file,
    upload_campaign_image,
    get_campaign_file,
)
from .sheets import (
    duplicate_member_sheet,
    list_sheet_sources,
)
from .categories import (
    list_categories,
    create_category,
    update_category,
    reorder_categories,
    set_resource_group_order,
    delete_category,
)
from ._response_schemas import (
    BannerFocusOut,
    BannerUploadOut,
    CampaignCategoryOut,
    LinkedResourceOut,
    MemberArtUploadOut,
    MemberTokenUploadOut,
    OwnerTokenUploadOut,
    TokenFileUpdateOut,
    TokenRecipeOut,
    MemberSheetOut,
    OkResponse,
    ResourceGroupOrderOut,
    SheetSourcesOut,
)


def register(router: APIRouter) -> None:
    """Banner, member art / tokens / sheets, owner token, token recipes, linked
    resources and campaign file uploads."""
    # --- Banner ---
    router.add_api_route(
        "/{campaign_id}/banner",
        upload_banner,
        methods=["POST"],
        summary="Upload campaign banner",
        response_model=BannerUploadOut,
    )
    # `get_banner` streams the image file itself (cached_file_response), so it stays
    # without a response_model — as do the art/sheet/file download routes below.
    router.add_api_route(
        "/{campaign_id}/banner", get_banner, methods=["GET"], summary="Get campaign banner image"
    )
    router.add_api_route(
        "/{campaign_id}/banner",
        delete_banner,
        methods=["DELETE"],
        summary="Remove campaign banner",
        status_code=204,
    )
    # Set the banner from an asset the server already holds, instead of a fresh
    # upload from the user's device (issue #286). The bytes are copied into the
    # banner directory, so `banner_path` and the GET route above are unchanged.
    router.add_api_route(
        "/{campaign_id}/banner/from-source",
        set_banner_from_source,
        methods=["POST"],
        summary="Set the banner from an existing image",
        description=(
            "Copies an image Grimoire already holds — a campaign file, library map "
            "or token, book cover, or audio artwork — into the campaign banner. "
            "Body: {source_type, source_id}. The caller must be able to read the "
            "source in its own right. Only the campaign's owner may set it."
        ),
        response_model=BannerUploadOut,
    )
    router.add_api_route(
        "/{campaign_id}/banner/focus",
        set_banner_focus,
        methods=["PUT"],
        summary="Set the banner focal point",
        description=(
            "Sets where the banner sits vertically inside the 2:1 hero, as a 0-100 "
            "percentage (50 = centred). Body: {focus_y}. Only the campaign's owner may set it."
        ),
        response_model=BannerFocusOut,
    )

    # --- Character art & sheets (keyed by CampaignMember id) ---
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/art",
        upload_member_art,
        methods=["POST"],
        summary="Upload a member's character art",
        response_model=MemberArtUploadOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/art",
        get_member_art,
        methods=["GET"],
        summary="Get a member's character art",
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/art",
        delete_member_art,
        methods=["DELETE"],
        summary="Remove a member's character art",
        status_code=204,
    )
    # A character's VTT token: a different picture from their portrait above, with
    # the same "the member themselves or the owner" permission rule.
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/token",
        upload_member_token,
        methods=["POST"],
        summary="Upload a member's character token",
        response_model=MemberTokenUploadOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/token",
        get_member_token,
        methods=["GET"],
        summary="Get a member's character token",
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/token",
        delete_member_token,
        methods=["DELETE"],
        summary="Remove a member's character token",
        status_code=204,
    )
    # The owner's token. The owner has no membership to hang one on, so it lives on
    # the campaign; only the owner sets it.
    router.add_api_route(
        "/{campaign_id}/owner/token",
        upload_owner_token,
        methods=["POST"],
        summary="Upload the campaign owner's token",
        response_model=OwnerTokenUploadOut,
    )
    router.add_api_route(
        "/{campaign_id}/owner/token",
        get_owner_token,
        methods=["GET"],
        summary="Get the campaign owner's token",
    )
    router.add_api_route(
        "/{campaign_id}/owner/token",
        delete_owner_token,
        methods=["DELETE"],
        summary="Remove the campaign owner's token",
        status_code=204,
    )
    # Reopening a stored token in the token editor. `kind` is member (a membership
    # id), owner (the campaign id) or file (a campaign file id); the recipe itself
    # is written by whichever upload stored the token.
    router.add_api_route(
        "/{campaign_id}/token-recipes/{kind}/{target_id}",
        get_token_recipe,
        methods=["GET"],
        summary="Get the token editor recipe a stored token was made with",
        response_model=TokenRecipeOut,
    )
    router.add_api_route(
        "/{campaign_id}/token-recipes/{kind}/{target_id}/source",
        get_token_recipe_source,
        methods=["GET"],
        summary="Get the device art a token recipe kept",
    )
    router.add_api_route(
        "/{campaign_id}/files/{file_id}/token",
        update_token_file,
        methods=["PUT"],
        summary="Replace a campaign image with a new version of the token (owner)",
        response_model=TokenFileUpdateOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/sheet",
        upload_member_sheet,
        methods=["POST"],
        summary="Upload a member's character sheet",
        response_model=MemberSheetOut,
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/sheet",
        get_member_sheet,
        methods=["GET"],
        summary="Download a member's character sheet",
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/sheet",
        delete_member_sheet,
        methods=["DELETE"],
        summary="Remove a member's character sheet",
        status_code=204,
    )
    router.add_api_route(
        "/{campaign_id}/members/{member_id}/sheet/duplicate",
        duplicate_member_sheet,
        methods=["POST"],
        summary="Duplicate a blank sheet into a member's slot",
        response_model=MemberSheetOut,
    )
    router.add_api_route(
        "/{campaign_id}/sheet-sources",
        list_sheet_sources,
        methods=["GET"],
        summary="List blank sheets a member can duplicate",
        response_model=SheetSourcesOut,
    )

    # --- Resources ---
    router.add_api_route(
        "/{campaign_id}/resources",
        list_resources,
        methods=["GET"],
        summary="List linked resources",
        response_model=list[LinkedResourceOut],
    )
    router.add_api_route(
        "/{campaign_id}/resources",
        add_resource,
        methods=["POST"],
        summary="Link a resource to a campaign",
        status_code=201,
        response_model=LinkedResourceOut,
    )
    router.add_api_route(
        "/{campaign_id}/resources/bulk",
        bulk_add_resources,
        methods=["POST"],
        summary="Link many resources at once",
        status_code=201,
        response_model=list[LinkedResourceOut],
    )
    router.add_api_route(
        "/{campaign_id}/resources/reorder",
        reorder_resources,
        methods=["PUT"],
        summary="Reorder resources (drag-and-drop)",
        response_model=OkResponse,
    )
    router.add_api_route(
        "/{campaign_id}/resources/{resource_id}",
        update_resource,
        methods=["PATCH"],
        summary="Update resource visibility/category",
        response_model=LinkedResourceOut,
    )
    router.add_api_route(
        "/{campaign_id}/resources/{resource_id}",
        remove_resource,
        methods=["DELETE"],
        summary="Unlink a resource",
        status_code=204,
    )

    # --- Campaign file uploads (linked as resource_type='file') ---
    router.add_api_route(
        "/{campaign_id}/files",
        upload_campaign_file,
        methods=["POST"],
        summary="Upload a campaign file (owner); links it as a resource",
        description=(
            "Uploads a file and links it as a `file` resource. Optional form fields "
            "`category_id` / `new_category_name` file it under a resource category "
            "in the same call. Only the campaign's owner may upload; an admin is held "
            "to the same rule, but not to the upload limits."
        ),
        status_code=201,
        response_model=LinkedResourceOut,
    )
    router.add_api_route(
        "/{campaign_id}/images",
        upload_campaign_image,
        methods=["POST"],
        summary="Upload an image (owner); links it as an image resource for note embedding",
        status_code=201,
        response_model=LinkedResourceOut,
    )
    router.add_api_route(
        "/{campaign_id}/files/{file_id}",
        get_campaign_file,
        methods=["GET"],
        summary="Download a campaign file (honours resource visibility)",
    )


def register_categories(router: APIRouter) -> None:
    """Resource categories and the resource panel's group order."""
    # --- Categories (reorder before /{category_id} to avoid routing conflict) ---
    router.add_api_route(
        "/{campaign_id}/categories",
        list_categories,
        methods=["GET"],
        summary="List categories (optionally filtered by kind)",
        response_model=list[CampaignCategoryOut],
    )
    router.add_api_route(
        "/{campaign_id}/categories",
        create_category,
        methods=["POST"],
        summary="Create a category",
        status_code=201,
        response_model=CampaignCategoryOut,
    )
    router.add_api_route(
        "/{campaign_id}/categories/reorder",
        reorder_categories,
        methods=["PUT"],
        summary="Reorder categories",
        response_model=OkResponse,
    )
    router.add_api_route(
        "/{campaign_id}/resource-group-order",
        set_resource_group_order,
        methods=["PUT"],
        summary="Set the resource panel's group display order (categories + type groups)",
        response_model=ResourceGroupOrderOut,
    )
    router.add_api_route(
        "/{campaign_id}/categories/{category_id}",
        update_category,
        methods=["PATCH"],
        summary="Rename a category",
        response_model=CampaignCategoryOut,
    )
    router.add_api_route(
        "/{campaign_id}/categories/{category_id}",
        delete_category,
        methods=["DELETE"],
        summary="Delete a category (mode: uncategorize | delete_items)",
        status_code=204,
    )
