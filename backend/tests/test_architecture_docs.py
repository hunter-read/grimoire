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
    """The Stack section's frontend bullet, its wrapped lines joined."""
    lines = _ARCHITECTURE.read_text(encoding="utf-8").splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("- **Frontend** - React ")), None)
    assert start is not None, "docs/architecture.md has no '- **Frontend** - React …' stack line"
    bullet = [lines[start]]
    for line in lines[start + 1 :]:
        if not line.startswith("  "):
            break
        bullet.append(line.strip())
    return " ".join(bullet)


def test_frontend_versions_match_package_json():
    deps = json.loads((_REPO / "frontend" / "package.json").read_text(encoding="utf-8"))
    versions = {**deps.get("devDependencies", {}), **deps.get("dependencies", {})}
    line = _stack_line()
    named = {
        ("react",): re.search(r"React (\d+)", line),
        ("vite",): re.search(r"Vite (\d+)", line),
        ("react-router-dom", "react-router"): re.search(r"React Router v(\d+)", line),
    }
    for packages, match in named.items():
        assert match, f"the stack line no longer names {packages[0]}'s version: {line}"
        spec = next((versions[p] for p in packages if p in versions), None)
        assert spec, f"frontend/package.json has none of {packages}"
        assert int(match.group(1)) == _major(spec), (
            f"docs/architecture.md says {packages[0]} {match.group(1)}, "
            f"frontend/package.json has {spec}"
        )


def test_workflow_count_matches_the_workflows_folder():
    folder = _REPO / ".github" / "workflows"
    workflows = sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])
    text = _PIPELINES.read_text(encoding="utf-8")
    match = re.search(r"Grimoire uses (\w+) GitHub Actions workflows", text)
    assert match, "docs/pipelines.md no longer says how many workflows there are"
    count = len(workflows)
    spelled = _NUMBERS[count] if count < len(_NUMBERS) else str(count)
    assert match.group(1) in (spelled, str(count)), [w.name for w in workflows]
    for workflow in workflows:
        assert f"`{workflow.name}`" in text, f"docs/pipelines.md does not describe {workflow.name}"
