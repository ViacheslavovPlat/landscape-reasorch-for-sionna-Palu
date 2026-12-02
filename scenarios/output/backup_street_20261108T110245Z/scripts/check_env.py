"""Stage 0: report installed packages and exercise one built-in Sionna link.

Run with the project's existing .venv. No downloads or installations.
Every run writes a new output directory, including failures.
"""
from __future__ import annotations

import hashlib
import inspect
import json
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
import platform
import subprocess
import sys
import traceback
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("sionna-rt", "mitsuba", "drjit", "osmnx", "geopandas", "shapely", "trimesh", "pytest")


def load_builtin_scene():
    """Load actual packaged geometry; exceptions deliberately propagate."""
    import sionna.rt as rt
    return rt.load_scene(rt.scene.simple_street_canyon)


def package_versions():
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def gpu_names():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return result.stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return ["Unknown: nvidia-smi unavailable or failed (does not prove no GPU)"]


def main():
    now = datetime.now(timezone.utc)
    output = ROOT / "output" / f"stage0_{now:%Y%m%dT%H%M%SZ}_{uuid4().hex[:8]}"
    output.mkdir(parents=True, exist_ok=False)
    versions = package_versions()
    missing = [name for name, version in versions.items() if version is None]
    report = {
        "stage": 0, "started_at_utc": now.isoformat(),
        "data_request_time_utc": None,
        "source": "Installed Sionna RT built-in simple_street_canyon; no network request",
        "python": sys.version, "executable": sys.executable,
        "platform": platform.platform(), "packages": versions,
        "missing_packages": missing, "gpu": gpu_names(),
        "status": "started", "mitsuba_backend": None,
    }
    print(f"Python: {platform.python_version()}")
    for name, version in versions.items():
        print(f"{name}: {version or 'MISSING'}")
    print("Missing packages: " + (", ".join(missing) or "none"))
    print("GPU: " + ", ".join(report["gpu"]))
    exit_code = 1
    try:
        required_missing = set(missing) & {"sionna-rt", "mitsuba", "drjit"}
        if required_missing:
            raise RuntimeError(f"Cannot run scene; missing: {sorted(required_missing)}")
        import sionna.rt as rt
        import mitsuba as mi

        report["mitsuba_backend"] = mi.variant()
        print(f"Mitsuba backend: {mi.variant()}")
        api = {
            "load_scene": rt.load_scene, "Scene.add": rt.Scene.add,
            "Transmitter": rt.Transmitter, "Receiver": rt.Receiver,
            "PlanarArray": rt.PlanarArray, "PathSolver": rt.PathSolver,
            "PathSolver.__call__": rt.PathSolver.__call__,
        }
        report["api_signatures"] = {name: str(inspect.signature(obj)) for name, obj in api.items()}
        config_path = ROOT / "data" / "palu" / "assumptions.json"
        config_bytes = config_path.read_bytes()
        config = json.loads(config_bytes)
        report["parameters"] = config
        report["assumptions_sha256"] = hashlib.sha256(config_bytes).hexdigest()
        report["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        scene_path = Path(rt.scene.simple_street_canyon)
        report["scene_file"] = str(scene_path)
        report["scene_asset_sha256"] = {
            str(p.relative_to(scene_path.parent)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(scene_path.parent.rglob("*")) if p.is_file()
        }
        scene = load_builtin_scene()
        report["scene_object_count"] = len(scene.objects)
        scene.frequency = config["frequency_hz"]
        scene.tx_array = rt.PlanarArray(**config["array"])
        scene.rx_array = rt.PlanarArray(**config["array"])
        scene.add(rt.Transmitter(name="stage0_tx", position=config["tx_position_m"],
                                 orientation=config["orientation_rad"], power_dbm=config["tx_power_dbm"]))
        scene.add(rt.Receiver(name="stage0_rx", position=config["rx_position_m"],
                              orientation=config["orientation_rad"]))
        paths = rt.PathSolver(deterministic=config["deterministic"])(scene, **config["solver"])
        # valid is [RX, RX antenna, TX, TX antenna, path]. We use 1 of each.
        valid = paths.valid.numpy()
        count = int(valid.sum())
        report["valid_mask_shape"] = list(valid.shape)
        report["number_of_paths"] = count
        print(f"Scene objects: {len(scene.objects)}")
        print(f"Number of valid paths: {count}")
        if count == 0:
            raise RuntimeError("No valid direct path for diagnostic positions; inspect geometry/backend")
        report["status"] = "passed"
        exit_code = 0
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    finally:
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        (output / "provenance.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Provenance: {output / 'provenance.json'}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
