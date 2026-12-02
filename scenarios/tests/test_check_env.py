"""Real scene-loading test: missing backend is a failure, not a silent skip."""
import importlib.util
import json
from pathlib import Path
import pytest


@pytest.fixture(scope="module")
def module():
    script = Path(__file__).resolve().parents[1] / "scripts" / "check_env.py"
    spec = importlib.util.spec_from_file_location("stage0_check_env", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_builtin_scene_loads(module):
    scene = module.load_builtin_scene()
    assert scene is not None
    assert len(scene.objects) > 0, "Expected real street-canyon geometry"
    assert len(scene.radio_materials) > 0, "Expected materials from the packaged scene"


def test_street_paths_and_fspl(module):
    config = json.loads((module.ROOT / "data/palu/assumptions.json").read_text(encoding="utf-8"))
    result = module.street_check(config)
    assert result["solver"]["max_depth"] >= 1
    assert result["direct_paths"] == 1
    assert result["reflected_paths"] > 0
    assert result["number_of_paths"] == result["direct_paths"] + result["reflected_paths"]
    assert result["delta_db"] is not None
    assert abs(result["delta_db"]) <= result["tolerance_db"]
