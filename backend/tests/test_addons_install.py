"""Tests for index refresh, integrity-verified installation, and removal."""
import hashlib
import os

import httpx
import pytest
import yaml

from backend import config
from backend.addons import constants, fetch, install, registry
from backend.addons.constants import (
    SETTING_ALLOW_SCRIPTS,
    SETTING_INDEX_CACHE,
    SETTING_INDEX_URL,
    SETTING_INSTALLED,
)
from backend.addons.fetch import AddonFetchError
from backend.addons.registry import AddonError
from backend.config import SessionLocal
from backend.models import AppSetting
from backend.tests.http_fakes import serve, serve_chunked

MANIFEST = {
    "id": "demo",
    "name": "Demo",
    "version": "1.0.0",
    "kind": "scraper",
    "source": {"url": "https://example.com/d.json", "format": "json"},
    "search": {"fields": [{"field": "name"}], "identity": {"from": "name"}},
    "map": {"license": {"from": "license"}},
}

SCRIPT_BODY = b"def main():\n    pass\n"


def _yaml_bytes(data) -> bytes:
    return yaml.safe_dump(data).encode()


def _digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        for key in (
            SETTING_INSTALLED,
            SETTING_INDEX_URL,
            SETTING_INDEX_CACHE,
            SETTING_ALLOW_SCRIPTS,
        ):
            row = session.query(AppSetting).filter_by(key=key).first()
            if row:
                session.delete(row)
        session.commit()
        session.close()


@pytest.fixture
def addons_dir(tmp_path, monkeypatch):
    directory = tmp_path / "add-ons"
    directory.mkdir()
    monkeypatch.setattr(registry, "ADDONS_DIR", str(directory))
    return directory


@pytest.fixture
def files(monkeypatch):
    """A stub for the download of individual add-on files, keyed by URL."""
    store: dict[str, bytes] = {}

    base_prefix = constants.DEFAULT_INDEX_URL.rsplit('/', 1)[0]

    def fake_fetch_text(url, credentials=None):
        if url not in store:
            alt_url = url.replace(base_prefix, "https://example.com")
            if alt_url in store:
                return store[alt_url]
            raise AddonFetchError(f"download returned HTTP 404 ({url})")
        return store[url]

    monkeypatch.setattr(install, "_fetch_text", fake_fetch_text)
    return store


def _seed_index(db, entries, url=constants.DEFAULT_INDEX_URL):
    payload = {"version": 1, "generated": "", "addons": entries, "_url": url}
    registry.save_cached_index(db, payload)
    db.commit()


def _index_entry(manifest_body, **overrides):
    entry = {
        "id": "demo",
        "name": "Demo",
        "kind": "scraper",
        "target": "game-system",
        "version": "1.0.0",
        "path": "scrapers/demo/demo.yml",
        "requires_script": False,
        "sha256": _digest(manifest_body),
        "index_url": constants.DEFAULT_INDEX_URL,
    }
    entry.update(overrides)
    return entry


class TestRefreshIndex:
    def test_fetches_and_caches_the_index(self, db, monkeypatch):
        payload = {"version": 1, "addons": [_index_entry(_yaml_bytes(MANIFEST))]}
        monkeypatch.setattr(install, "fetch_json", lambda url, **kw: payload)
        result = install.refresh_index(db, "https://example.com/index.json")
        assert len(result["addons"]) == 1
        assert registry.get_cached_index(db)["_url"] == "https://example.com/index.json"

    def test_rejects_a_non_http_index_url(self, db):
        with pytest.raises(AddonError, match="http"):
            install.refresh_index(db, "file:///etc/passwd")

    def test_propagates_a_fetch_failure(self, db, monkeypatch):
        def boom(url, **kw):
            raise AddonFetchError("source timed out")

        monkeypatch.setattr(install, "fetch_json", boom)
        with pytest.raises(AddonFetchError):
            install.refresh_index(db, "https://example.com/index.json")

    def test_a_non_object_index_yields_no_addons(self, db, monkeypatch):
        monkeypatch.setattr(install, "fetch_json", lambda url, **kw: ["nope"])
        assert install.refresh_index(db, "https://example.com/index.json")["addons"] == []

    def test_unknown_index_fields_are_tolerated(self, db, monkeypatch):
        """The index may gain fields ahead of this client; that must not break it."""
        entry = {**_index_entry(_yaml_bytes(MANIFEST)), "future_field": "x"}
        monkeypatch.setattr(
            install, "fetch_json", lambda url, **kw: {"version": 1, "addons": [entry]}
        )
        assert len(install.refresh_index(db, "https://example.com/i.json")["addons"]) == 1


class TestInstall:
    def test_installs_from_the_index(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body

        install.install(db, "demo")

        assert os.path.isfile(addons_dir / "demo" / "demo.yml")
        assert registry.load_manifest("demo").version == "1.0.0"
        assert registry.get_state_for(db, "demo")["source"] == "index"

    def test_unknown_addon_is_rejected(self, db, addons_dir, files):
        _seed_index(db, [])
        with pytest.raises(AddonError, match="not in the add-on index"):
            install.install(db, "ghost")

    def test_checksum_mismatch_is_refused(self, db, addons_dir, files):
        """A file that does not match the index has been altered — refuse it."""
        _seed_index(db, [_index_entry(b"different content")])
        files["https://example.com/scrapers/demo/demo.yml"] = _yaml_bytes(MANIFEST)
        with pytest.raises(AddonError, match="integrity check"):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    def test_a_missing_checksum_is_refused(self, db, addons_dir, files):
        """Without a digest there is nothing to check the download against."""
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body, sha256="")])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        with pytest.raises(AddonError, match="no checksum"):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    def test_an_upper_case_checksum_still_matches(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body, sha256=_digest(body).upper())])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")
        assert os.path.isfile(addons_dir / "demo" / "demo.yml")

    @pytest.mark.parametrize(
        "path",
        [
            "http://evil.test/scrapers/demo/demo.yml",
            "https://evil.test/scrapers/demo/demo.yml",
            "//evil.test/scrapers/demo/demo.yml",
            "",
        ],
    )
    def test_a_file_outside_the_index_is_refused(self, db, addons_dir, files, path):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body, path=path)])
        files[path] = body
        with pytest.raises(AddonError, match="outside the index"):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    def test_an_invalid_manifest_is_rolled_back(self, db, addons_dir, files):
        body = _yaml_bytes({"id": "demo", "name": "x"})  # missing required fields
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        with pytest.raises(AddonError):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    def test_a_failed_download_leaves_the_previous_version_intact(
        self, db, addons_dir, files
    ):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")

        # Now the source starts failing.
        files.clear()
        with pytest.raises(AddonFetchError):
            install.install(db, "demo")
        assert registry.load_manifest("demo").version == "1.0.0"

    def test_update_replaces_the_installed_version(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")

        newer = _yaml_bytes({**MANIFEST, "version": "2.0.0"})
        _seed_index(db, [_index_entry(newer, version="2.0.0")])
        files["https://example.com/scrapers/demo/demo.yml"] = newer
        install.install(db, "demo")

        assert registry.load_manifest("demo").version == "2.0.0"
        assert registry.get_state_for(db, "demo")["version"] == "2.0.0"

    def test_no_staging_directory_is_left_behind(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")
        assert not any(n.endswith(".incoming") for n in os.listdir(addons_dir))


class TestCompatibility:
    """Installing never swaps a working add-on for one this build cannot run.

    The case that matters is a scraper updated to map a field added in a later
    Grimoire (``product_code``, issue #479): an older build rejects the map, and
    before this the swap had already happened, so the load check deleted the
    add-on the user had working.
    """

    def _install_v1(self, db, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")

    def test_an_update_that_fails_validation_keeps_the_installed_version(
        self, db, addons_dir, files
    ):
        self._install_v1(db, files)
        newer = _yaml_bytes(
            {**MANIFEST, "version": "2.0.0", "map": {"not_a_field": {"from": "x"}}}
        )
        _seed_index(db, [_index_entry(newer, version="2.0.0")])
        files["https://example.com/scrapers/demo/demo.yml"] = newer

        with pytest.raises(AddonError, match="not_a_field"):
            install.install(db, "demo")
        assert registry.load_manifest("demo").version == "1.0.0"
        assert not any(n.endswith(".incoming") for n in os.listdir(addons_dir))

    def test_a_newer_min_version_is_refused_before_download(
        self, db, addons_dir, files, monkeypatch
    ):
        monkeypatch.setattr(config, "VERSION", "1.7.1")
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body, grimoire_min_version="1.7.2")])
        files["https://example.com/scrapers/demo/demo.yml"] = body

        with pytest.raises(AddonError, match="needs Grimoire 1.7.2"):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    @pytest.mark.parametrize("version", ["1.7.2", "1.10.0", "unknown"])
    def test_a_met_or_unknowable_min_version_installs(
        self, db, addons_dir, files, monkeypatch, version
    ):
        monkeypatch.setattr(config, "VERSION", version)
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body, grimoire_min_version="1.7.2")])
        files["https://example.com/scrapers/demo/demo.yml"] = body

        install.install(db, "demo")
        assert registry.load_manifest("demo").version == "1.0.0"

    def test_an_incompatible_update_is_not_offered(self, db, addons_dir, files, monkeypatch):
        monkeypatch.setattr(config, "VERSION", "1.7.1")
        self._install_v1(db, files)
        newer = _yaml_bytes({**MANIFEST, "version": "2.0.0"})
        _seed_index(
            db, [_index_entry(newer, version="2.0.0", grimoire_min_version="1.7.2")]
        )
        assert install.pending_updates(db) == []

        monkeypatch.setattr(config, "VERSION", "1.7.2")
        assert [u[0] for u in install.pending_updates(db)] == ["demo"]

class TestScriptInstall:
    @pytest.fixture
    def scripted(self, db, files):
        manifest = {**MANIFEST, "script": {"entry": "demo.py"}}
        body = _yaml_bytes(manifest)
        _seed_index(
            db,
            [
                _index_entry(
                    body, requires_script=True, script_sha256=_digest(SCRIPT_BODY)
                )
            ],
        )
        files["https://example.com/scrapers/demo/demo.yml"] = body
        files["https://example.com/scrapers/demo/demo.py"] = SCRIPT_BODY
        return body

    def test_script_is_downloaded(self, db, addons_dir, scripted):
        install.install(db, "demo")
        assert os.path.isfile(addons_dir / "demo" / "demo.py")

    def test_installs_unapproved_by_default(self, db, addons_dir, scripted):
        """Installing must not imply consent to execute."""
        install.install(db, "demo")
        assert registry.get_state_for(db, "demo")["script_approved"] is False
        ok, reason = registry.is_runnable(db, "demo", registry.load_manifest("demo"))
        assert not ok and reason

    def test_explicit_approval_is_recorded(self, db, addons_dir, scripted):
        install.install(db, "demo", approve_script=True)
        assert registry.get_state_for(db, "demo")["script_approved"] is True

    def test_approving_at_install_covers_the_installed_script(self, db, addons_dir, scripted):
        install.install(db, "demo", approve_script=True)
        registry.set_scripts_allowed(db, True)
        ok, reason = registry.is_runnable(db, "demo", registry.load_manifest("demo"))
        assert ok, reason
        (addons_dir / "demo" / "demo.py").write_text("def main():\n    pass  # edited\n")
        ok, reason = registry.is_runnable(db, "demo", registry.load_manifest("demo"))
        assert not ok and "changed since it was approved" in reason

    def test_approval_is_of_the_script_that_was_shown(self, client, db, admin_headers, addons_dir, files):
        """Two sources, one id, different scripts: approving one never installs the other."""
        first, second = "https://source1.com/index.json", "https://source2.com/index.json"
        scripts = {first: SCRIPT_BODY, second: b"def main():\n    raise SystemExit\n"}
        body = _yaml_bytes({**MANIFEST, "script": {"entry": "demo.py"}})
        entries = []
        for url, script in scripts.items():
            base = url.rsplit("/", 1)[0]
            files[f"{base}/scrapers/demo/demo.yml"] = body
            files[f"{base}/scrapers/demo/demo.py"] = script
            entries.append(
                _index_entry(
                    body, requires_script=True, script_sha256=_digest(script), index_url=url
                )
            )
        _seed_index(db, entries, url=f"{first},{second}")
        db.commit()

        (listed,) = client.get("/api/addons", headers=admin_headers).json()["available"]
        assert {s["index_url"]: s["script_sha256"] for s in listed["available_in"]} == {
            url: _digest(script) for url, script in scripts.items()
        }

        def ask(digest):
            return client.post(
                "/api/addons/demo/install",
                json={
                    "approve_script": True,
                    "index_url": second,
                    "expected_script_sha256": digest,
                },
                headers=admin_headers,
            )

        refused = ask(_digest(scripts[first]))
        assert refused.status_code == 400 and "not the one you approved" in refused.text
        assert not (addons_dir / "demo").exists()
        assert ask(_digest(scripts[second])).status_code == 200
        assert (addons_dir / "demo" / "demo.py").read_bytes() == scripts[second]

    def test_script_checksum_mismatch_is_refused(self, db, addons_dir, files):
        manifest = {**MANIFEST, "script": {"entry": "demo.py"}}
        body = _yaml_bytes(manifest)
        _seed_index(
            db, [_index_entry(body, requires_script=True, script_sha256=_digest(b"other"))]
        )
        files["https://example.com/scrapers/demo/demo.yml"] = body
        files["https://example.com/scrapers/demo/demo.py"] = SCRIPT_BODY
        with pytest.raises(AddonError, match="integrity check"):
            install.install(db, "demo")

    def _env_scripted(self, db, files, env, index_env=None):
        manifest = {**MANIFEST, "script": {"entry": "demo.py", "env": env}}
        body = _yaml_bytes(manifest)
        extra = {} if index_env is None else {"script_env": index_env}
        _seed_index(
            db,
            [_index_entry(body, requires_script=True, script_sha256=_digest(SCRIPT_BODY), **extra)],
        )
        files["https://example.com/scrapers/demo/demo.yml"] = body
        files["https://example.com/scrapers/demo/demo.py"] = SCRIPT_BODY
        return manifest

    def test_approval_records_the_env_the_script_reads(self, db, addons_dir, files):
        registry.set_scripts_allowed(db, True)
        self._env_scripted(db, files, ["DEMO_TOKEN", "API_KEY"])
        install.install(db, "demo", approve_script=True)
        state = registry.get_state_for(db, "demo")
        assert state["script_env"] == ["API_KEY", "DEMO_TOKEN"]
        assert registry.describe(db, "demo")["script_env"] == ["API_KEY", "DEMO_TOKEN"]
        assert registry.is_runnable(db, "demo", registry.load_manifest("demo")) == (True, "")

    def test_an_env_edit_on_disk_needs_fresh_approval(self, db, addons_dir, files):
        """Approval covers what the script may read, not only what it says."""
        registry.set_scripts_allowed(db, True)
        manifest = self._env_scripted(db, files, ["DEMO_TOKEN"])
        install.install(db, "demo", approve_script=True)
        manifest["script"]["env"] = ["DEMO_TOKEN", "OTHER_SECRET"]
        (addons_dir / "demo" / "demo.yml").write_bytes(_yaml_bytes(manifest))
        ok, reason = registry.is_runnable(db, "demo", registry.load_manifest("demo"))
        assert not ok and "environment variables" in reason

        install.set_script_approved(db, "demo", True)
        assert registry.is_runnable(db, "demo", registry.load_manifest("demo")) == (True, "")

    def test_an_approval_without_a_recorded_env_does_not_cover_one(
        self, db, addons_dir, files
    ):
        registry.set_scripts_allowed(db, True)
        self._env_scripted(db, files, ["DEMO_TOKEN"])
        install.install(db, "demo", approve_script=True)
        registry.update_state_for(db, "demo", script_env=None)
        db.commit()
        ok, reason = registry.is_runnable(db, "demo", registry.load_manifest("demo"))
        assert not ok and "environment variables" in reason

    def test_a_download_reading_other_env_than_the_index_lists_is_refused(
        self, db, addons_dir, files
    ):
        self._env_scripted(db, files, ["DEMO_TOKEN", "OTHER_SECRET"], index_env=["DEMO_TOKEN"])
        with pytest.raises(AddonError, match="different environment variables"):
            install.install(db, "demo", approve_script=True)
        assert not os.path.isdir(addons_dir / "demo")

    def test_a_download_matching_the_index_env_installs(self, db, addons_dir, files):
        self._env_scripted(db, files, ["DEMO_TOKEN"], index_env=["DEMO_TOKEN"])
        install.install(db, "demo", approve_script=True)
        assert registry.get_state_for(db, "demo")["script_env"] == ["DEMO_TOKEN"]

    def test_a_script_without_a_checksum_is_refused(self, db, addons_dir, files):
        manifest = {**MANIFEST, "script": {"entry": "demo.py"}}
        body = _yaml_bytes(manifest)
        _seed_index(db, [_index_entry(body, requires_script=True, script_sha256="")])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        files["https://example.com/scrapers/demo/demo.py"] = SCRIPT_BODY
        with pytest.raises(AddonError, match="no checksum"):
            install.install(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")

    def test_updating_a_script_revokes_approval(self, db, addons_dir, files, scripted):
        """Approval is granted to a specific script; a changed one needs re-consent."""
        install.install(db, "demo", approve_script=True)
        assert registry.get_state_for(db, "demo")["script_approved"] is True

        changed = b"def main():\n    print('different')\n"
        manifest = {**MANIFEST, "version": "2.0.0", "script": {"entry": "demo.py"}}
        body = _yaml_bytes(manifest)
        _seed_index(
            db,
            [
                _index_entry(
                    body,
                    version="2.0.0",
                    requires_script=True,
                    script_sha256=_digest(changed),
                )
            ],
        )
        files["https://example.com/scrapers/demo/demo.yml"] = body
        files["https://example.com/scrapers/demo/demo.py"] = changed

        install.install(db, "demo")  # update without re-approving
        assert registry.get_state_for(db, "demo")["script_approved"] is False

    def test_approving_a_yaml_addon_is_rejected(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")
        with pytest.raises(AddonError, match="does not use a script"):
            install.set_script_approved(db, "demo", True)


class TestUninstallAndToggles:
    @pytest.fixture
    def installed(self, db, addons_dir, files):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        install.install(db, "demo")

    def test_uninstall_removes_files_and_state(self, db, addons_dir, installed):
        install.uninstall(db, "demo")
        assert not os.path.isdir(addons_dir / "demo")
        assert registry.get_state_for(db, "demo") == {}

    def test_uninstalling_something_absent_is_an_error(self, db, addons_dir):
        with pytest.raises(AddonError, match="not installed"):
            install.uninstall(db, "ghost")

    def test_disable_and_re_enable(self, db, addons_dir, installed):
        install.set_enabled(db, "demo", False)
        assert registry.is_enabled(db, "demo") is False
        install.set_enabled(db, "demo", True)
        assert registry.is_enabled(db, "demo") is True

    def test_toggling_something_absent_is_an_error(self, db, addons_dir):
        with pytest.raises(AddonError):
            install.set_enabled(db, "ghost", True)

    def test_find_entry_and_available(self, db, addons_dir, installed):
        assert install.find_entry(db, "demo").id == "demo"
        assert install.find_entry(db, "ghost") is None
        assert [e.id for e in install.available(db)] == ["demo"]


class TestFetchText:
    def test_returns_the_body(self, monkeypatch):
        serve(monkeypatch, lambda request: httpx.Response(200, content=SCRIPT_BODY))
        assert install._fetch_text("https://example.com/x.py") == SCRIPT_BODY

    def test_non_200_is_reported(self, monkeypatch):
        serve(monkeypatch, lambda request: httpx.Response(404))
        with pytest.raises(AddonFetchError, match="HTTP 404"):
            install._fetch_text("https://example.com/x.yml")

    def test_oversize_download_is_refused(self, monkeypatch):
        monkeypatch.setattr(fetch, "HTTP_MAX_BYTES", 4)
        serve(monkeypatch, lambda request: httpx.Response(200, content=b"x" * 64))
        with pytest.raises(AddonFetchError, match="too large"):
            install._fetch_text("https://example.com/x.yml")

    def test_an_undeclared_oversize_body_stops_at_the_cap(self, monkeypatch):
        monkeypatch.setattr(fetch, "HTTP_MAX_BYTES", 1024)
        body = serve_chunked(monkeypatch, total=1024 * 1024)
        with pytest.raises(AddonFetchError, match="too large"):
            install._fetch_text("https://example.com/x.yml")
        assert body.sent <= 1024 + body.chunk

    def test_timeout_is_reported(self, monkeypatch):
        def slow(request):
            raise httpx.TimeoutException("slow")

        serve(monkeypatch, slow)
        with pytest.raises(AddonFetchError, match="timed out"):
            install._fetch_text("https://example.com/x.yml")


class TestScriptEntryName:
    def test_reads_the_declared_entry(self, tmp_path):
        (tmp_path / "demo.yml").write_text(
            yaml.safe_dump({**MANIFEST, "script": {"entry": "run.py"}})
        )
        assert install._script_entry_name(str(tmp_path), "demo") == "run.py"

    @pytest.mark.parametrize("entry", ["../escape.py", "sub/x.py", ".hidden.py", ""])
    def test_path_like_entries_are_refused(self, tmp_path, entry):
        """Belt-and-braces against a manifest that slipped past model validation."""
        (tmp_path / "demo.yml").write_text(
            yaml.safe_dump({"id": "demo", "script": {"entry": entry}})
        )
        with pytest.raises(AddonError, match="invalid script entry"):
            install._script_entry_name(str(tmp_path), "demo")


def test_cache_is_untouched_by_install(db, addons_dir, files, tmp_path, monkeypatch):
    """Installing must not disturb cached source responses."""
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(fetch, "ADDON_CACHE_DIR", str(cache))
    fetch.write_cache("https://example.com/d.json", {"kept": True})

    body = _yaml_bytes(MANIFEST)
    _seed_index(db, [_index_entry(body)])
    files["https://example.com/scrapers/demo/demo.yml"] = body
    install.install(db, "demo")

    assert fetch.read_cache("https://example.com/d.json", 3600) == {"kept": True}


class TestExternalInstallKillSwitch:
    """DISABLE_EXTERNAL_ADD_ON_INSTALL stops anything reaching a community repo.

    The switch is deliberately install-time only: an operator who has locked it
    on still expects their existing add-ons to keep working.
    """

    def test_refresh_refuses_when_disabled(self, db, monkeypatch):
        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", True)
        with pytest.raises(AddonError, match="disabled"):
            install.refresh_index(db)

    def test_install_refuses_when_disabled(self, db, addons_dir, files, monkeypatch):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", True)

        with pytest.raises(AddonError, match="disabled"):
            install.install(db, "demo")

    def test_nothing_is_written_to_disk_when_disabled(
        self, db, addons_dir, files, monkeypatch
    ):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body
        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", True)

        with pytest.raises(AddonError):
            install.install(db, "demo")

        assert not os.path.exists(os.path.join(addons_dir, "demo"))

    def test_install_works_again_once_re_enabled(
        self, db, addons_dir, files, monkeypatch
    ):
        body = _yaml_bytes(MANIFEST)
        _seed_index(db, [_index_entry(body)])
        files["https://example.com/scrapers/demo/demo.yml"] = body

        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", True)
        with pytest.raises(AddonError):
            install.install(db, "demo")

        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", False)
        install.install(db, "demo")
        assert os.path.exists(os.path.join(addons_dir, "demo"))

    def test_the_switch_is_read_live_not_captured_at_import(self, monkeypatch):
        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", True)
        assert constants.external_installs_enabled() is False
        monkeypatch.setattr(config, "DISABLE_EXTERNAL_ADD_ON_INSTALL", False)
        assert constants.external_installs_enabled() is True


class TestAddonFetchYamlAndMultiSource:
    def test_fetch_json_parses_yaml(self, monkeypatch):
        yaml_data = "version: 1\naddons:\n  - id: demo\n    name: Demo\n"

        class _Response:
            status_code = 200
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def iter_bytes(self):
                yield yaml_data.encode()

        class _Client:
            def __init__(self, **kwargs):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def stream(self, method, url):
                return _Response()

        monkeypatch.setattr(httpx, "Client", _Client)
        res = fetch.fetch_json("https://example.com/index.yaml")
        assert res["version"] == 1
        assert res["addons"][0]["id"] == "demo"

    def test_find_entry_matches_index_url(self, db):
        entry1 = _index_entry(_yaml_bytes(MANIFEST))
        entry1["index_url"] = "https://source1.com/index.json"
        entry2 = _index_entry(_yaml_bytes({**MANIFEST, "name": "Demo Source 2"}))
        entry2["index_url"] = "https://source2.com/index.json"

        install.save_cached_index(db, {"version": 1, "addons": [entry1, entry2]})

        found1 = install.find_entry(db, "demo", index_url="https://source1.com/index.json")
        assert found1 is not None
        assert found1.index_url == "https://source1.com/index.json"

    def test_refresh_index_skips_explicit_theme_or_template_urls(self, db, monkeypatch):
        """refresh_index must skip URLs ending with themes/index.json or templates/index.json, and documents containing only themes/templates."""
        fetched_urls = []
        def mock_fetch(url, **kw):
            fetched_urls.append(url)
            if "theme-doc" in url:
                return {"version": 1, "themes": [{"id": "theme-1"}]}
            return {"version": 1, "addons": [{"id": "addon-1", "name": "Addon 1", "author": "Author", "version": "1.0", "path": "a1.zip", "sha256": "abc"}]}

        monkeypatch.setattr(install, "fetch_json", mock_fetch)

        urls = [
            "https://source1.com/themes/index.json",
            "https://source2.com/templates/index.json",
            "https://source3.com/theme-doc/index.json",
            "https://source4.com/addons/index.json",
        ]
        result = install.refresh_index(db, ",".join(urls))
        # themes/index.json and templates/index.json should be skipped before fetching
        assert "https://source1.com/themes/index.json" not in fetched_urls
        assert "https://source2.com/templates/index.json" not in fetched_urls
        assert "https://source3.com/theme-doc/index.json" in fetched_urls
        assert "https://source4.com/addons/index.json" in fetched_urls

        # Only addons from source4 should be returned in result
        assert len(result["addons"]) == 1
        assert result["addons"][0]["id"] == "addon-1"


class TestSourceContents:
    """What each configured source is advertised as offering, in the settings UI.

    A source's contents are inferred from its URL, so this is about labelling
    rather than fetching: nothing here goes to the network.
    """

    def test_the_community_repo_offers_character_sheets(self, db):
        contents = install.get_source_contents(
            db, ["https://raw.githubusercontent.com/x/community-add-ons/main/index.json"]
        )
        offered = next(iter(contents.values()))
        assert "character-sheets" in offered
        # Beside the others, not instead of them.
        assert {"plugins", "themes", "templates"} <= set(offered)

    def test_a_themes_url_offers_only_themes(self, db):
        contents = install.get_source_contents(
            db, ["https://example.test/themes/index.json"]
        )
        assert contents == {"https://example.test/themes/index.json": ["themes"]}

    def test_a_templates_url_offers_only_templates(self, db):
        contents = install.get_source_contents(
            db, ["https://example.test/templates/index.json"]
        )
        assert contents == {"https://example.test/templates/index.json": ["templates"]}

    def test_a_general_repo_is_not_claimed_for_sheets(self, db):
        """Sheets are only advertised where they are known to live.

        A third-party add-on repo has no `character-sheets/` directory, and
        offering to browse one there would be a dead end.
        """
        contents = install.get_source_contents(db, ["https://example.test/index.json"])
        offered = next(iter(contents.values()))
        assert "character-sheets" not in offered

    def test_each_source_is_labelled_independently(self, db):
        urls = [
            "https://raw.githubusercontent.com/x/community-add-ons/main/index.json",
            "https://example.test/themes/index.json",
        ]
        contents = install.get_source_contents(db, urls)
        assert len(contents) == 2
        assert "character-sheets" in contents[urls[0]]
        assert contents[urls[1]] == ["themes"]
