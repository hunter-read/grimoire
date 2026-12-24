"""Installing, updating, and removing add-ons from a community index.

The index is a JSON catalogue (see the community-add-ons repo). Files are
fetched relative to the index URL, verified against the digests the index
declares, and written into ``DATA_PATH/add-ons/<id>/``.
"""
import hashlib
import logging
import os
import shutil
from typing import Optional
from urllib.parse import urljoin, urlsplit

from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..models import ConnectorConnection, ConnectorSend

from . import credentials as source_credentials
from .urls import index_url_problem
from .. import config
from ..config import release_connection
from .constants import (
    HTTP_TIMEOUT,
    external_installs_enabled,
    is_trusted_index_url,
)
from .credentials import SourceCredentials
from .fetch import AddonFetchError, download_file, fetch_json
from .manifest import AddonIndex, IndexEntry
from .registry import (
    AddonError,
    AddonNotInstalledError,
    addon_dir,
    drop_state_for,
    get_cached_index,
    get_index_url,
    get_state_for,
    is_newer,
    load_manifest,
    read_manifest_file,
    save_cached_index,
    script_digest,
    script_env,
    update_state_for,
)

logger = logging.getLogger("grimoire.addons")


def _assert_external_installs_enabled() -> None:
    """Refuse before any network call when the operator has locked installs off.

    Uninstalling, enabling, and running an already-installed add-on stay
    available — this only stops new content being pulled from the internet.
    """
    if not external_installs_enabled():
        raise AddonError("Installing add-ons from a community repository is disabled")


def _fetch_text(url: str, credentials: Optional[SourceCredentials] = None) -> bytes:
    """GET a text file (manifest or script) under the shared network limits.

    ``credentials`` carries a private source's token, so the files an
    authenticated index lists can be downloaded with it too.
    """
    return download_file(
        url, what="add-on", error=AddonFetchError, timeout=HTTP_TIMEOUT, credentials=credentials
    )


def refresh_index(db: Session, url: Optional[str] = None) -> dict:
    """Fetch the community index and cache it.  Returns the parsed index plus any errors."""
    _assert_external_installs_enabled()
    index_urls_str = (url or get_index_url(db)).strip()
    index_urls = [u.strip() for u in index_urls_str.split(",") if u.strip()]
    if not index_urls:
        raise AddonError("no index URLs configured")

    # Every URL is checked before any is fetched, so a bad one refuses the whole
    # refresh without reaching out to the good ones first.
    for index_url in index_urls:
        problem = index_url_problem(index_url)
        if problem:
            raise AddonError(problem)

    all_addons = []
    errors = []
    generated = ""
    creds = source_credentials.load(db)
    # Each source can take up to HTTP_TIMEOUT to answer; the cache is written
    # afterwards in a transaction of its own.
    release_connection(db)

    for index_url in index_urls:
        # If the URL explicitly points to a theme or note template index, do not fetch add-ons from it
        if index_url.endswith("themes/index.json") or index_url.endswith("templates/index.json"):
            logger.debug("Skipping add-on index fetch for non-addon index URL %s", index_url)
            continue

        try:
            raw = fetch_json(index_url, user_agent=f"Grimoire/{config.VERSION}", credentials=creds)
            if isinstance(raw, dict) and ("themes" in raw or "templates" in raw or "folders" in raw) and "addons" not in raw and "plugins" not in raw:
                logger.debug("Skipping add-on index fetch for explicit theme/template index %s", index_url)
                continue
            index = AddonIndex(**raw) if isinstance(raw, dict) else AddonIndex()
        except AddonFetchError as exc:
            # Skip unreachable or dead sources so remaining healthy sources still populate
            logger.warning("Failed to fetch add-on index from %s: %s", index_url, exc)
            errors.append({"url": index_url, "error": str(exc)})
            continue
        except ValidationError as exc:
            # Skip malformed index documents that fail schema validation
            logger.warning("Index %s is not in the expected format: %s", index_url, exc)
            errors.append({"url": index_url, "error": f"invalid format: {exc}"})
            continue

        if not generated:
            generated = index.generated

        for addon in index.addons:
            addon_dict = addon.model_dump()
            addon_dict["index_url"] = index_url
            all_addons.append(addon_dict)

    if not all_addons and index_urls and errors:
        if len(errors) == 1:
            raise AddonFetchError(errors[0]["error"])
        raise AddonFetchError("Could not fetch from any configured add-on index")

    payload = {
        "version": 1,
        "generated": generated,
        "addons": all_addons,
        "_url": index_urls[0] if index_urls else "",
        "errors": errors,
    }
    save_cached_index(db, payload)
    db.commit()
    logger.info("Refreshed add-on index from %d source(s) (%d add-on(s))", len(index_urls), len(all_addons))
    return payload


def get_source_contents(db: Session, index_urls: list[str]) -> dict[str, list[str]]:
    """Determine available content types (plugins, themes, templates, sheets) for each configured index URL."""
    from .constants import DEFAULT_INDEX_URL

    result: dict[str, list[str]] = {}
    cached_addons = get_cached_index(db).get("addons", [])

    for url in index_urls:
        norm_url = url.strip().rstrip("/")
        contents: list[str] = []

        if norm_url.endswith("themes/index.json"):
            result[url] = ["themes"]
            continue
        if norm_url.endswith("templates/index.json"):
            result[url] = ["templates"]
            continue
        # Note this cannot claim a URL ending `character-sheets/index.json` for
        # sheets alone: that is equally the repo-root index of a *branch* named
        # `character-sheets`, which offers everything. Sheets are reported
        # below, beside themes and templates.

        # 1. Plugins
        has_plugins = False
        if cached_addons:
            has_plugins = any(a.get("index_url", "").strip().rstrip("/") == norm_url for a in cached_addons)
        if not has_plugins and (
            not cached_addons
            or norm_url == DEFAULT_INDEX_URL.strip().rstrip("/")
            or not norm_url.endswith(("/themes/index.json", "/templates/index.json"))
        ):
            has_plugins = True
        if has_plugins:
            contents.append("plugins")

        # 2. Themes, 3. Templates & 4. Character sheets (supported on official default repository and general repos)
        is_community_repo = norm_url == DEFAULT_INDEX_URL.strip().rstrip("/") or "community-add-ons" in norm_url
        if is_community_repo or not norm_url.endswith(("/themes/index.json", "/templates/index.json")):
            contents.append("themes")
        if is_community_repo:
            contents.append("templates")
            contents.append("character-sheets")

        result[url] = contents

    return result


def _index_entries(db: Session) -> list[IndexEntry]:
    cached = get_cached_index(db)
    entries = cached.get("addons") or []
    out = []
    for entry in entries:
        try:
            out.append(IndexEntry(**entry))
        except ValidationError:
            continue
    return out


def find_entry(db: Session, addon_id: str, index_url: Optional[str] = None) -> Optional[IndexEntry]:
    for entry in _index_entries(db):
        if entry.id == addon_id:
            if index_url and entry.index_url != index_url:
                continue
            return entry
    return None


def available(db: Session) -> list[IndexEntry]:
    return _index_entries(db)


def _verify(body: bytes, expected: str, what: str) -> None:
    """Reject a download whose digest does not match the index.

    The index is the thing the user chose to trust; a file that does not match
    it has been altered in transit or at rest, and we refuse it either way. An
    entry with no digest gives nothing to check against, so it is refused too:
    every file an add-on installs is one the index vouched for.
    """
    if not expected:
        raise AddonError(f"{what} has no checksum in the add-on index")
    actual = hashlib.sha256(body).hexdigest()
    if actual != expected.strip().lower():
        raise AddonError(
            f"{what} failed its integrity check (expected {expected[:12]}…, "
            f"got {actual[:12]}…)"
        )


def file_url(index_url: str, path: str) -> str:
    """Where an index entry's file lives, resolved against the index.

    ``path`` is relative to the index. An absolute URL, or one that resolves to
    another host, is refused: the index may say where its files are, but not
    send the download somewhere else - over plain http, say, where the digest
    proves nothing. Pinned to the index's host, a file inherits its https.
    """
    if not path or urlsplit(path).scheme or path.startswith("//"):
        raise AddonError(f"add-on index entry names a file outside the index: {path!r}")
    url = urljoin(index_url, path)
    base, target = urlsplit(index_url), urlsplit(url)
    if (target.scheme, target.netloc) != (base.scheme, base.netloc):
        raise AddonError(f"add-on index entry names a file outside the index: {path!r}")
    return url


def needs_newer_grimoire(entry: IndexEntry) -> bool:
    """Whether ``entry`` declares a ``grimoire_min_version`` above this build.

    An add-on that maps a field this build does not have fails validation, so
    installing it would at best error and at worst replace a working older
    version. A build that does not know its own version (a source checkout with
    no VERSION file) is never blocked - refusing every add-on there is worse than
    the rare install that turns out too new, which validation still catches.
    """
    needed = (entry.grimoire_min_version or "").strip()
    if not needed or config.VERSION == "unknown":
        return False
    return is_newer(needed, config.VERSION)


def install(
    db: Session,
    addon_id: str,
    approve_script: bool = False,
    index_url: Optional[str] = None,
    expected_script_sha256: Optional[str] = None,
) -> dict:
    """Install or update one add-on from the cached index.

    A script-backed add-on is written to disk either way, but is only marked
    approved when the caller passes ``approve_script`` — and the approval is
    recorded against the script's digest, so a later update that changes the
    script drops back to unapproved. An update that keeps the approved script
    byte for byte, and the environment variables it may read, keeps its
    approval: consent was given to that code, and it has not changed.

    ``expected_script_sha256`` is the digest whoever approved was shown. A script
    with another one - from a different source, or published since - is refused
    rather than installed as approved.
    """
    _assert_external_installs_enabled()
    entry = find_entry(db, addon_id, index_url=index_url)
    if entry is None:
        raise AddonError(
            f"'{addon_id}' is not in the add-on index - try refreshing it"
        )
    if needs_newer_grimoire(entry):
        raise AddonError(
            f"'{addon_id}' v{entry.version} needs Grimoire {entry.grimoire_min_version} "
            f"or newer (this is {config.VERSION}) - update Grimoire first"
        )

    if (
        approve_script
        and entry.requires_script
        and expected_script_sha256 is not None
        and expected_script_sha256.strip().lower() != entry.script_sha256.strip().lower()
    ):
        raise AddonError(
            f"the script of '{addon_id}' is not the one you approved - refresh the add-on "
            "index and look at it again"
        )

    index_urls = get_index_url(db).split(",")
    default_index_url = index_urls[0].strip() if index_urls else ""
    manifest_index_url = entry.index_url or get_cached_index(db).get("_url") or default_index_url

    # Script-backed add-ons from unverified (third-party) repositories require explicit consent to install.
    is_verified_source = is_trusted_index_url(manifest_index_url)
    requires_explicit_consent = entry.requires_script and not is_verified_source

    if requires_explicit_consent and not approve_script:
        raise AddonError(
            f"Installing script-backed add-on '{addon_id}' from an unverified source repository requires explicit script approval consent"
        )

    creds = source_credentials.load(db)
    approved_script = _approved_script(db, addon_id)
    # Everything the install reads is in hand; don't hold a pooled connection
    # through the downloads. The install state is written in a new transaction.
    release_connection(db)

    manifest_url = file_url(manifest_index_url, entry.path)
    manifest_body = _fetch_text(manifest_url, creds)
    _verify(manifest_body, entry.sha256, "add-on manifest")

    target_dir = addon_dir(addon_id)
    staging = f"{target_dir}.incoming"
    # Stage into a sibling directory and swap, so a failed download never
    # leaves a half-installed add-on where a working one used to be.
    if os.path.isdir(staging):
        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)

    try:
        staged_manifest = os.path.join(staging, f"{addon_id}.yml")
        with open(staged_manifest, "wb") as fh:
            fh.write(manifest_body)
        # Validate before the swap: a manifest this build cannot load (a field it
        # does not know, say) must leave the installed version working rather
        # than replace it and then be removed by the load check below.
        staged = read_manifest_file(staged_manifest, addon_id)
        if entry.script_env is not None and sorted(entry.script_env) != script_env(staged):
            # The index showed the admin one list before approval; the
            # download must not quietly read others.
            raise AddonError(
                f"'{addon_id}' declares different environment variables than the add-on index lists"
            )

        script_digest = ""
        if entry.requires_script:
            # Read the staged manifest to learn the script filename rather than
            # trusting the index's word for it.
            script_name = _script_entry_name(staging, addon_id)
            script_url = file_url(manifest_index_url, f"{os.path.dirname(entry.path)}/{script_name}")
            script_body = _fetch_text(script_url, creds)
            _verify(script_body, entry.script_sha256, "add-on script")
            with open(os.path.join(staging, script_name), "wb") as fh:
                fh.write(script_body)
            script_digest = hashlib.sha256(script_body).hexdigest()

        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir)
        os.makedirs(os.path.dirname(target_dir), exist_ok=True)
        os.replace(staging, target_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    # Fail loudly if what we just installed does not actually load.
    try:
        manifest = load_manifest(addon_id)
    except AddonError:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise

    record = update_state_for(
        db,
        addon_id,
        version=manifest.version,
        source="index",
        index_url=manifest_index_url,
        enabled=True,
        script_sha256=script_digest,
        script_env=script_env(manifest),
        script_approved=bool(
            manifest.requires_script
            and (approve_script or approved_script == (script_digest, script_env(manifest)))
        ),
    )
    db.commit()
    logger.info("Installed add-on '%s' v%s", addon_id, manifest.version)
    return record


def _approved_script(db: Session, addon_id: str) -> Optional[tuple[str, list[str]]]:
    """The approved script's digest and env names, as approval recorded them.

    None when the add-on is not installed or its script is not approved.
    """
    state = get_state_for(db, addon_id)
    if not state.get("script_approved") or not state.get("script_sha256"):
        return None
    return str(state["script_sha256"]), sorted(state.get("script_env") or [])


def _script_entry_name(directory: str, addon_id: str) -> str:
    """Read ``script.entry`` out of a staged manifest, safely."""
    from ..services import untrusted_yaml

    with open(os.path.join(directory, f"{addon_id}.yml"), "r", encoding="utf-8") as fh:
        data = untrusted_yaml.safe_load(fh)
    entry = ((data or {}).get("script") or {}).get("entry", "")
    if not entry or "/" in entry or "\\" in entry or entry.startswith("."):
        raise AddonError("add-on declares an invalid script entry")
    return str(entry)


def update_entry(
    entries: list[IndexEntry], addon_id: str, state: dict
) -> Optional[IndexEntry]:
    """The index entry an installed add-on updates from, or None when it has none.

    ``entries`` is the whole cached index. Only an add-on installed from an
    index updates, and from the source it was installed from while that source
    is still configured. One placed by hand updates the way it was installed,
    even when an index offers an add-on with the same id: that is someone
    else's add-on, not a newer version of this one.
    """
    if state.get("source") != "index":
        return None
    candidates = [e for e in entries if e.id == addon_id]
    index_url = state.get("index_url")
    if index_url and any(e.index_url == index_url for e in entries):
        return next((e for e in candidates if e.index_url == index_url), None)
    # Installed before sources were recorded, or from a source since removed
    # (the default index has moved before): the first source that has it.
    return candidates[0] if candidates else None


def pending_updates(db: Session) -> list[tuple[str, str, str, str]]:
    """Installed add-ons with a newer version in the cached index.

    Returns ``(id, installed_version, available_version, index_url)`` quadruples.
    """
    from .registry import load_all

    index_entries = _index_entries(db)
    out = []
    for addon_id, manifest in load_all().items():
        entry = update_entry(index_entries, addon_id, get_state_for(db, addon_id))

        # An update this build cannot install is not offered: "Update all" would
        # only report it as a failure every time.
        if entry and is_newer(entry.version, manifest.version) and not needs_newer_grimoire(entry):
            out.append((addon_id, manifest.version, entry.version, entry.index_url))
    return out


def update_all(db: Session) -> dict:
    """Update every installed add-on that has a newer version available.

    Failures are collected rather than raised: one unreachable add-on should
    not stop the rest from updating. Script approval carries over only when the
    script and its env names are unchanged; a changed script must be
    re-approved, which ``install`` enforces.
    """
    updated: list[dict] = []
    failed: list[dict] = []
    for addon_id, from_version, to_version, index_url in pending_updates(db):
        try:
            install(db, addon_id, index_url=index_url)
            updated.append({"id": addon_id, "from": from_version, "to": to_version})
        except (AddonError, AddonFetchError) as exc:
            logger.warning("Add-on '%s' failed to update: %s", addon_id, exc)
            failed.append({"id": addon_id, "error": str(exc)})
    return {"updated": updated, "failed": failed}


def uninstall(db: Session, addon_id: str) -> None:
    """Remove an add-on's directory and forget its state."""
    target = addon_dir(addon_id)
    if not os.path.isdir(target):
        raise AddonNotInstalledError(f"add-on '{addon_id}' is not installed")
    shutil.rmtree(target, ignore_errors=True)
    drop_state_for(db, addon_id)
    # A connector's users saved keys for it: they go with it, rather than wait
    # sealed in the database for a service nothing can reach any more.
    db.query(ConnectorConnection).filter_by(connector_id=addon_id).delete(
        synchronize_session=False
    )
    db.query(ConnectorSend).filter_by(connector_id=addon_id).delete(synchronize_session=False)
    db.commit()
    logger.info("Uninstalled add-on '%s'", addon_id)


def set_enabled(db: Session, addon_id: str, enabled: bool, *, commit: bool = True) -> dict:
    """Turn an add-on on or off. ``commit=False`` leaves the commit to the caller."""
    load_manifest(addon_id)  # 404s a request for something not installed
    record = update_state_for(db, addon_id, enabled=enabled)
    if commit:
        db.commit()
    return record


def set_script_approved(
    db: Session, addon_id: str, approved: bool, *, commit: bool = True
) -> dict:
    """Grant or revoke script approval.

    Approving records the SHA-256 of the script on disk right now, and the
    environment variables it declares, so the approval covers exactly that file
    reading exactly those (see ``registry.is_runnable``). Every check runs
    before anything is written, and ``commit=False`` leaves the commit to the
    caller.
    """
    manifest = load_manifest(addon_id)
    if not approved:
        record = update_state_for(db, addon_id, script_approved=False)
        if commit:
            db.commit()
        return record
    if not manifest.requires_script:
        raise AddonError(f"add-on '{addon_id}' does not use a script")
    digest = script_digest(manifest)
    if not digest:
        raise AddonError(f"add-on '{addon_id}' script is missing")
    record = update_state_for(
        db,
        addon_id,
        script_approved=True,
        script_sha256=digest,
        script_env=script_env(manifest),
    )
    if commit:
        db.commit()
    return record
