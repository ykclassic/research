from __future__ import annotations

from importlib.metadata import version
from pathlib import Path


def test_render_fastapi_pin_matches_ci_installed_version() -> None:
    """Keep Render's requirements install aligned with the CI pyproject install."""
    requirements = Path(__file__).parents[1] / "requirements.txt"
    fastapi_requirement = next(
        line.strip()
        for line in requirements.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("fastapi==")
    )
    expected_version = fastapi_requirement.partition("==")[2]

    assert expected_version
    assert version("fastapi") == expected_version
