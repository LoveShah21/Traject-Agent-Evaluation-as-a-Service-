import sys
from pathlib import Path
import pytest

# Ensure all packages and apps are in python path
root = Path(__file__).parent.parent
sys.path.insert(0, str(root / "apps" / "api" / "src"))
sys.path.insert(0, str(root / "apps" / "worker" / "src"))
sys.path.insert(0, str(root / "apps" / "reference-agent" / "src"))
sys.path.insert(0, str(root / "packages" / "schemas" / "src"))
sys.path.insert(0, str(root / "packages" / "trajectory" / "src"))
sys.path.insert(0, str(root / "packages" / "evaluator-sdk" / "src"))
sys.path.insert(0, str(root / "packages" / "regression" / "src"))
