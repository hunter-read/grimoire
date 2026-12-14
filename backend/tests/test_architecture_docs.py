"""The developer docs name the versions and workflows the repo actually has.

``docs/architecture.md`` names the frontend's major versions and
``docs/pipelines.md`` counts the GitHub Actions workflows. Both drift silently
when a dependency or a workflow changes, so they are checked here against
``frontend/package.json`` and ``.github/workflows/``.
"""
import json
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_ARCHITECTURE = _REPO / "docs" / "architecture.md"
_PIPELINES = _REPO / "docs" / "pipelines.md"

_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def _major(spec: str) -> int:
    """The major version a package.json range starts from: ``^19.3.1`` is 19."""
    match = re.search(r"\d+", spec)
    assert match, spec
    return int(match.group())


def _stack_line() -> str:
    text = _ARCHITECTURE.read_text(encoding="utf-8")
    line = next((ln for ln in text.splitlines() if ln.startswith("- **Frontend** - React ")), None)
    assert line, "docs/architecture.md has no '- **Frontend** - React …' stack line"
    return line


def test_frontend_versions_match_package_json():
    deps = json.loads((_REPO / "frontend" / "package.json").read_text(encoding="utf-8"))
    versions = {**deps.get("devDependencies", {}), **deps.get("dependencies", {})}
    line = _stack_line()
    named = {
        "react": re.search(r"React (\d+)", line),
        "vite": re.search(r"Vite (\d+)", line),
        "react-router-dom": re.search(r"React Router v(\d+)", line),
    }
    for package, match in named.items():
        assert match, f"the stack line no longer names {package}'s version: {line}"
        assert int(match.group(1)) == _major(versions[package]), (
            f"docs/architecture.md says {package} {match.group(1)}, "
            f"frontend/package.json has {versions[package]}"
        )


def test_workflow_count_matches_the_workflows_folder():
    workflows = sorted((_REPO / ".github" / "workflows").glob("*.yml"))
    text = _PIPELINES.read_text(encoding="utf-8")
    match = re.search(r"Grimoire uses (\w+) GitHub Actions workflows", text)
    assert match, "docs/pipelines.md no longer says how many workflows there are"
    assert match.group(1) == _NUMBERS[len(workflows)], [w.name for w in workflows]
    for workflow in workflows:
        assert f"`{workflow.name}`" in text, f"docs/pipelines.md does not describe {workflow.name}"
