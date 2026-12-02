"""Stage 0: report installed packages and exercise one built-in Sionna link.

Run with the project's existing .venv. No downloads or installations.
Every run writes a new output directory, including failures.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
import platform
import subprocess
import sys
import traceback
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("sionna-rt", "mitsuba", "drjit", "numpy", "osmnx", "geopandas", "shapely", "trimesh", "pytest")


def fspl_db(distance_m, frequency_hz, speed_m_s):
    """Free-space power loss for aligned isotropic antennas (dimensionless ratio in dB)."""
    if not all(math.isfinite(v) and v > 0 for v in (distance_m, frequency_hz, speed_m_s)):
        raise ValueError("Distance, frequency and speed must be positive and finite")
    return 20 * math.log10(4 * math.pi * distance_m * frequency_hz / speed_m_s)


def configure_radio(scene, config, tx_position, rx_position):
    import sionna.rt as rt
    scene.frequency = config["frequency_hz"]
    scene.tx_array = rt.PlanarArray(**config["array"])
    scene.rx_array = rt.PlanarArray(**config["array"])
    scene.add(rt.Transmitter(name="stage0_tx", position=tx_position,
                            orientation=config["orientation_rad"], power_dbm=config["tx_power_dbm"]))
    scene.add(rt.Receiver(name="stage0_rx", position=rx_position,
                         orientation=config["orientation_rad"]))


def street_check(config):
    """Trace a street-level link and compare only its direct coefficient with Friis."""
    import numpy as np
    import sionna.rt as rt
    from scipy.constants import speed_of_light

    settings = config["street_check"]
    scene = load_builtin_scene()
    boxes = []
    for shape in scene.mi_scene.shapes():
        box = shape.bbox()
        boxes.append({"id": shape.id(), "min_m": list(map(float, box.min)),
                      "max_m": list(map(float, box.max))})
    floors = [box for box in boxes if box["id"] == settings["floor_shape_id"]]
    if len(floors) != 1 or floors[0]["min_m"][2] != floors[0]["max_m"][2]:
        raise ValueError("Expected one horizontal floor; inspect the installed scene")
    floor = floors[0]
    z = floor["max_m"][2] + settings["antenna_height_above_floor_m"]
    tx = [*settings["tx_xy_m"], z]
    rx = [*settings["rx_xy_m"], z]
    if tx[1] != rx[1]:
        raise ValueError("This diagnostic corridor check requires a line parallel to X")
    for position in (tx, rx):
        if not all(floor["min_m"][i] < position[i] < floor["max_m"][i] for i in (0, 1)):
            raise ValueError("Street endpoint outside floor bounds")
    # AABB rejection is conservative: reject even a potential overlap.
    for box in boxes:
        if box["id"] == floor["id"]:
            continue
        overlap = (box["min_m"][1] <= tx[1] <= box["max_m"][1]
                   and box["min_m"][0] <= max(tx[0], rx[0])
                   and box["max_m"][0] >= min(tx[0], rx[0])
                   and box["max_m"][2] >= floor["max_m"][2])
        if overlap:
            raise ValueError(f"Street corridor overlaps building bounds: {box['id']}")
    configure_radio(scene, config, tx, rx)
    options = dict(config["solver"])
    options.update(max_depth=settings["max_depth"], specular_reflection=True,
                   samples_per_src=settings["samples_per_src"],
                   max_num_paths_per_src=settings["max_num_paths_per_src"])
    if options["max_depth"] < 1:
        raise ValueError("Street check requires max_depth >= 1")
    paths = rt.PathSolver(deterministic=config["deterministic"])(scene, **options)
    mask = paths.valid.numpy()
    # RT 2.2.0 synthetic_array exposes [RX, TX, path] for valid,
    # although the property docstring lists antenna axes as well.
    if mask.shape[:-1] not in ((1, 1), (1, 1, 1, 1)):
        raise ValueError("Expected one TX/RX with one antenna each")
    valid = mask.reshape(-1)
    slots = valid.size
    if slots == 0:
        raise RuntimeError("Street check returned no path slots")
    interactions = paths.interactions.numpy().reshape(options["max_depth"], slots)
    real, imag = (a.numpy().reshape(-1).astype(np.float64) for a in paths.a)
    direct = valid & np.all(interactions == rt.InteractionType.NONE, axis=0)
    reflected = valid & np.any((interactions & rt.InteractionType.SPECULAR) != 0, axis=0)
    distance = math.dist(tx, rx)
    if settings["speed_of_light_m_s"] != speed_of_light:
        raise ValueError("Configured speed of light differs from Sionna")
    reference = fspl_db(distance, config["frequency_hz"], settings["speed_of_light_m_s"])
    records = []
    for index in np.flatnonzero(valid):
        power_gain = float(real[index] ** 2 + imag[index] ** 2)
        records.append({"slot": int(index), "interactions": interactions[:, index].tolist(),
                        "direct": bool(direct[index]), "reflected": bool(reflected[index]),
                        "gain_linear": power_gain,
                        "loss_db": -10 * math.log10(power_gain) if power_gain > 0 else None})
    direct_records = [r for r in records if r["direct"]]
    measured = direct_records[0]["loss_db"] if len(direct_records) == 1 else None
    delta = measured - reference if measured is not None else None
    return {
        "tx_position_m": tx, "rx_position_m": rx, "scene_bounds": boxes,
        "solver": options, "distance_m": distance, "number_of_paths": int(valid.sum()),
        "direct_paths": int(direct.sum()), "reflected_paths": int(reflected.sum()),
        "has_reflections": bool(reflected.any()), "paths": records,
        "valid_mask_shape": list(mask.shape),
        "fspl_db": reference, "direct_loss_db": measured, "delta_db": delta,
        "tolerance_db": settings["fspl_tolerance_db"],
        "passed": (len(direct_records) == 1 and bool(reflected.any()) and delta is not None
                   and abs(delta) <= settings["fspl_tolerance_db"]),
    }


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
        configure_radio(scene, config, config["tx_position_m"], config["rx_position_m"])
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
        print("Street-level check: tracing direct and single-reflection paths...", flush=True)
        street = street_check(config)
        report["street_check"] = street
        print(f"Street paths: {street['number_of_paths']}; direct: {street['direct_paths']}; "
              f"reflected: {street['reflected_paths']}")
        print(f"Street direct loss: {street['direct_loss_db']} dB; "
              f"FSPL: {street['fspl_db']:.9f} dB; difference: {street['delta_db']} dB")
        if not street["passed"]:
            raise RuntimeError("Street reflection / direct-path FSPL check failed; see provenance")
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
