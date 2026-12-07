"""Tests proving strict virtual-only isolation and absence of live execution."""

import ast
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from backend.app.core.exceptions import VirtualExecutionProhibitedError
from backend.app.domain import ExecutionMode, VirtualOnly, assert_virtual_only
from backend.app.main import create_app

_FORBIDDEN_BROKER_EXECUTION_PACKAGES = frozenset(
    {
        "kiteconnect",
        "upstox_client",
        "fyers_apiv3",
        "dhanhq",
        "smartapi",
        "breeze_connect",
        "angelbroking",
        "ccxt",
        "ib_insync",
        "alpaca",
    }
)

_FORBIDDEN_EXECUTION_ROUTE_FRAGMENTS = (
    "/orders",
    "/place-order",
    "/modify-order",
    "/cancel-order",
    "/broker",
    "/execute",
)


def test_virtual_only_model_rejects_non_virtual_modes() -> None:
    """VirtualOnly must reject any execution mode or flag enabling live execution."""
    guard = VirtualOnly()
    assert guard.execution_mode == ExecutionMode.VIRTUAL_ONLY
    assert guard.allow_live_execution is False
    assert guard.broker_oms_enabled is False

    with pytest.raises(ValidationError):
        VirtualOnly.model_validate({"execution_mode": "LIVE"})

    with pytest.raises(ValidationError):
        VirtualOnly.model_validate({"allow_live_execution": True})

    with pytest.raises(ValidationError):
        VirtualOnly.model_validate({"broker_oms_enabled": True})


def test_assert_virtual_only_raises_prohibited_error() -> None:
    """assert_virtual_only must fail closed on non-VIRTUAL_ONLY strings."""
    assert assert_virtual_only("VIRTUAL_ONLY").execution_mode == ExecutionMode.VIRTUAL_ONLY
    with pytest.raises(VirtualExecutionProhibitedError):
        assert_virtual_only("LIVE")


def test_fastapi_exposes_zero_execution_routes() -> None:
    """Verify no order-execution endpoints or mutating order routes exist on FastAPI app."""
    app = create_app()
    api_routes = [route for route in app.routes if isinstance(route, APIRoute)]
    for route in api_routes:
        lowered_path = route.path.lower()
        for fragment in _FORBIDDEN_EXECUTION_ROUTE_FRAGMENTS:
            assert fragment not in lowered_path, f"Forbidden execution route found: {route.path}"
        assert route.methods is not None
        assert route.methods <= {"GET", "HEAD", "OPTIONS"}


def test_backend_imports_contain_zero_broker_execution_sdks() -> None:
    """Scan backend Python AST to confirm zero broker execution SDKs are imported."""
    backend_root = Path(__file__).resolve().parent.parent / "backend"
    py_files = list(backend_root.rglob("*.py"))
    assert len(py_files) > 0

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_pkg = alias.name.split(".")[0].lower()
                    assert root_pkg not in _FORBIDDEN_BROKER_EXECUTION_PACKAGES, (
                        f"Forbidden broker SDK '{alias.name}' imported in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_pkg = node.module.split(".")[0].lower()
                assert root_pkg not in _FORBIDDEN_BROKER_EXECUTION_PACKAGES, (
                    f"Forbidden broker SDK '{node.module}' imported in {py_file}"
                )
