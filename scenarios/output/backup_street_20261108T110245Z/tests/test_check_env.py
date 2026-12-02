"""Real scene-loading test: missing backend is a failure, not a silent skip."""
import importlib.util
from pathlib import Path


def test_builtin_scene_loads():
    script = Path(__file__).resolve().parents[1] / "scripts" / "check_env.py"
    spec = importlib.util.spec_from_file_location("stage0_check_env", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scene = module.load_builtin_scene()
    assert scene is not None
    assert len(scene.objects) > 0, "Expected real street-canyon geometry"
    assert len(scene.radio_materials) > 0, "Expected materials from the packaged scene"
