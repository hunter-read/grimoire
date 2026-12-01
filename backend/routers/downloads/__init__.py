"""Downloads package — stream library content as zip / tar archives."""
from pathlib import Path

from fastapi import APIRouter, Depends

from ...auth import require_not_guest
from ...config import LIBRARY_PATH

# Package-level constants — tests patch these attributes and ``_safe_filepath``
# reads them lazily on each call so the patch is honoured. The root both as
# configured, which links inside the library are followed from (issue #978), and
# resolved, for a path that arrived resolved.
_LIBRARY_DIR = LIBRARY_PATH
_LIBRARY_ROOT = Path(LIBRARY_PATH).resolve()

from ._helpers import _safe_arcname  # noqa: E402  re-exported for tests
from .core import download_archive  # noqa: E402

router = APIRouter(prefix="/downloads", tags=["downloads"])
# Archives are built from library folders, systems and tags, not from campaign
# shares, so none of them is scoped to what a guest may read: guests are blocked
# outright, as from the library list routes (issue #519).
router.add_api_route(
    "/archive",
    download_archive,
    methods=["GET"],
    summary="Download an archive of files",
    description=(
        "Stream a collection of files as a single archive. `fmt` controls the "
        "format: `zip` (default), `tar`, `tar.gz`, `tar.bz2`. `type` controls "
        "the scope: `system`, `system_category`, `book_folder`, `map_folder`, "
        "`token_folder`, `audio_folder`, `tag` (everything carrying a tag, "
        "grouped by resource type), `tag_type` (one type's slice of a tag), "
        "`tag_folder` (one tagged folder), or `library_folder` (admin-only; any "
        "folder as it sits on disk, indexed or not)."
    ),
    dependencies=[Depends(require_not_guest)],
)


__all__ = ["router", "_safe_arcname", "_LIBRARY_ROOT"]
