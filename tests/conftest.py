import os
import sys
from pathlib import Path
import pytest

# The in-process suite drives the ASGI app with no database behind it, so no API
# key can be resolved. Authorization is disabled here and exercised explicitly:
# tests/unit/test_rbac.py toggles it back on with a stubbed key lookup, and
# tests/integration/ proves enforcement against the real running stack.
os.environ.setdefault("AUTH_ENABLED", "false")

# Ensure all packages and apps are in python path
root = Path(__file__).parent.parent
sys.path.insert(0, str(root / "apps" / "api" / "src"))
sys.path.insert(0, str(root / "apps" / "worker" / "src"))
sys.path.insert(0, str(root / "apps" / "reference-agent" / "src"))
sys.path.insert(0, str(root / "packages" / "schemas" / "src"))
sys.path.insert(0, str(root / "packages" / "trajectory" / "src"))
sys.path.insert(0, str(root / "packages" / "evaluator-sdk" / "src"))
sys.path.insert(0, str(root / "packages" / "regression" / "src"))
