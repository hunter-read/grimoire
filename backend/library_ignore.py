"""``.grimoireignore`` support for the library scanner (issue #224).

A ``.grimoireignore`` file uses the same syntax as ``.gitignore`` /
``.dockerignore`` (git's *gitignore* dialect): one pattern per line, blank
lines and ``#`` comments ignored, ``!`` negation to re-include, ``/`` to anchor
or mark a directory, and ``**`` for arbitrary-depth matching.

Files and directories matched by an ignore rule are skipped by the scanner, so
they never appear in the library UI.  Rules are **cumulative and nested** like
git: a ``.grimoireignore`` at the library root applies everywhere, and one in a
subfolder adds rules for its own subtree.  Each file's patterns are matched
relative to the directory that file lives in.

The public entry point is :class:`IgnoreMatcher`, built once per scan from the
library root and queried per path with :meth:`IgnoreMatcher.is_ignored`.
"""

import logging
import os
from pathlib import Path
from typing import Optional

from pathspec import PathSpec

logger = logging.getLogger("grimoire.indexer")

# Name of the per-directory ignore file, mirroring ``.gitignore``.
IGNORE_FILENAME = ".grimoireignore"


class IgnoreMatcher:
    """Resolves ``.grimoireignore`` rules for paths under a library root.

    Ignore files are loaded lazily and cached per directory, so a full scan
    reads each ``.grimoireignore`` at most once.  Matching walks from the
    library root down to the path's own directory, applying each directory's
    patterns relative to that directory (git semantics), with deeper and
    later rules overriding shallower ones — including ``!`` re-inclusion.
    """

    def __init__(self, library_root: str) -> None:
        # Both spellings of the root. Walked paths are matched against the
        # root as configured first: a folder linked into the library (issue
        # #978) resolves to somewhere outside it, so only its spelled path says
        # which ignore files above it apply. The resolved root catches paths that
        # arrived resolved (macOS ``/var`` -> ``/private/var``).
        self._lexical_root = Path(os.path.normpath(os.path.abspath(library_root)))
        self._root = Path(library_root).resolve()
        # dir (resolved) -> compiled PathSpec, or None when that dir has no
        # ignore file.  None is cached too, so a missing file is stat'd once.
        self._cache: dict[Path, Optional[PathSpec]] = {}
        # parent dir as the caller spelled it -> (resolved dir, the rules that
        # apply under it, shallowest first). See ``_rules_for``.
        self._rules: dict[str, tuple[Path, list[tuple[Path, PathSpec]]]] = {}

    def _spec_for_dir(self, directory: Path) -> Optional[PathSpec]:
        """Load and cache the PathSpec for a single directory's ignore file."""
        if directory in self._cache:
            return self._cache[directory]
        spec: Optional[PathSpec] = None
        ignore_file = directory / IGNORE_FILENAME
        try:
            if ignore_file.is_file():
                lines = ignore_file.read_text(encoding="utf-8").splitlines()
                spec = PathSpec.from_lines("gitignore", lines)
        except OSError as exc:
            logger.warning(f"Could not read {ignore_file}: {exc}")
        self._cache[directory] = spec
        return spec

    @staticmethod
    def _ancestors(directory: Path, root: Path) -> list[Path]:
        """Return [root, …, directory], shallowest first, or [] if outside root.

        ``directory`` must be spelled the way ``root`` is.
        """
        if directory != root and root not in directory.parents:
            return []
        chain = [directory]
        while chain[-1] != root:
            chain.append(chain[-1].parent)
        chain.reverse()
        return chain

    def _rules_for(self, directory: str) -> tuple[Path, list[tuple[Path, PathSpec]]]:
        """``directory`` as matched, and each ancestor's ignore rules, cached.

        A directory spelled under the configured root is matched as spelled, so
        a linked folder's contents still answer to the ignore files above the
        link. Only one that is not is resolved - which stats every component of
        it, so doing it per file cost the missing-file sweep 15-20 ``lstat``
        calls a record - half an hour a pass over a large library on a Docker
        Desktop bind mount (issue #748). Files share directories, so each
        directory is worked out once, and a file under no rules needs no stat.
        """
        cached = self._rules.get(directory)
        if cached is None:
            spelled = Path(os.path.normpath(os.path.abspath(directory)))
            if spelled == self._lexical_root or self._lexical_root in spelled.parents:
                matched, root = spelled, self._lexical_root
            else:
                try:
                    matched = Path(directory).resolve()
                except (OSError, RuntimeError):  # RuntimeError: a link loop, before 3.13
                    matched = Path(directory)
                root = self._root
            rules = []
            for ancestor in self._ancestors(matched, root):
                spec = self._spec_for_dir(ancestor)
                if spec is not None:
                    rules.append((ancestor, spec))
            cached = self._rules[directory] = (matched, rules)
        return cached

    def is_ignored(self, path: str, is_dir: bool) -> bool:
        """Return True if `path` is excluded by any applicable ignore rule.

        `path` is an absolute filesystem path.  `is_dir` must be True for
        directories so that directory-only patterns (``foo/``) match correctly.
        Deeper directories' rules are evaluated after shallower ones, so a
        nested ``.grimoireignore`` can override (including re-include via ``!``)
        what an ancestor ignored; the last matching rule wins, as in git.
        """
        # The parent is spelled the same way as its ancestor chain (see
        # ``_rules_for``); otherwise a symlink in the root (e.g. macOS ``/var``
        # -> ``/private/var``) makes relpath produce a bogus ``../..`` prefix
        # that never matches. Neither spelling needs the path to exist, so this
        # works for the removed-file reconciliation case too.
        parent, name = os.path.split(path.rstrip(os.sep) or path)
        matched_parent, rules = self._rules_for(parent)
        if not rules:
            return False
        p = matched_parent / name
        result = False
        for ancestor, spec in rules:
            # Patterns in `ancestor`'s ignore file are relative to `ancestor`.
            rel = os.path.relpath(str(p), str(ancestor)).replace(os.sep, "/")
            if is_dir:
                rel += "/"
            match = spec.check_file(rel)
            if match.include is not None:
                result = match.include
        return result
