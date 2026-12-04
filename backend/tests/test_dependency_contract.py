from __future__ import annotations

from importlib.metadata import version
from pathlib import Path


def _requirements_pin(contents: str, package: str) -> str:
    prefix = f"{package}=="
    matches = [
        line.strip()[len(prefix):]
        for line in contents.splitlines()
        if line.strip().startswith(prefix)
    ]
    assert len(matches) == 1, f"Expected exactly one {package} requirements pin, found {len(matches)}"
    return matches[0]


def _pyproject_pin(contents: str, package: str) -> str:
    prefix = f'"{package}=='
    matches = [
        line.strip()[len(prefix):-2]
        for line in contents.splitlines()
        if line.strip().startswith(prefix) and line.strip().endswith('",')
    ]
    assert len(matches) == 1, f"Expected exactly one {package} pyproject pin, found {len(matches)}"
    return matches[0]


def test_render_runtime_dependencies_match_ci_dependency_contract() -> None:
    """Render and CI must install the same explicitly pinned ASGI stack."""
    root = Path(__file__).parents[1]
    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")

    for package in ("fastapi", "starlette"):
        render_pin = _requirements_pin(requirements, package)
        ci_pin = _pyproject_pin(pyproject, package)

        assert render_pin == ci_pin
        assert version(package) == render_pin


def test_fastapi_telemetry_regression_is_not_reintroduced() -> None:
    """The known-bad FastAPI release line must not return unnoticed."""
    assert version("fastapi") == "0.141.1"
    assert version("starlette") == "1.3.1"
