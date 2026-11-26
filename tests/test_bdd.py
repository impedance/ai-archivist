"""Executable product specs: Gherkin scenarios bound to RFC-001 acceptance criteria.

Run: pytest tests/test_bdd.py (fast, no Docker) — part of `make check`.
Full lifecycle through the browser stays in tests/test_e2e.py (`make verify`).
"""
from pytest_bdd import scenarios

pytest_plugins = "steps_product"

scenarios("features")
