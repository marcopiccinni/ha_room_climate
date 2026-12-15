"""Pytest bootstrap.

The pure modules (``measurements``, ``aggregator``, ``derived``) have no Home
Assistant imports. When Home Assistant is not installed we register synthetic
packages so they can be imported without executing ``__init__.py``, and the
integration tests under ``tests/ha`` are skipped.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "ha_room_climate"

HAS_HA = importlib.util.find_spec("pytest_homeassistant_custom_component") is not None

collect_ignore: list[str] = []

if HAS_HA:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
else:
    collect_ignore.append("ha")
    if "custom_components" not in sys.modules:
        parent = types.ModuleType("custom_components")
        parent.__path__ = [str(ROOT / "custom_components")]
        sys.modules["custom_components"] = parent
        package = types.ModuleType("custom_components.ha_room_climate")
        package.__path__ = [str(COMPONENT)]
        sys.modules["custom_components.ha_room_climate"] = package
