"""Extrude real OSM footprints to a local metric Sionna RT scene, without Blender.

Default source/provenance must exist: no invented building or centre fallback.
All numerical modelling choices are read from data/palu/assumptions.json.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata
import inspect
import json
import math
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET

import geopandas as gpd
import numpy as np
import shapely
from shapely.affinity import translate
from shapely.geometry import box
import trimesh

from fetch_osm import ROOT, save_json, sha256


def positive_number(value, allow_m=False):
    if value is None or isinstance(value, bool):
        return None
    pattern = r"\s*([+]?(?:\d+(?:\.\d*)?|\.\d+))" + (r"\s*(?:m)?\s*" if allow_m else r"\s*")
    match = re.fullmatch(pattern, str(value), flags=re.IGNORECASE)
    if match is None:
        return None
    number = float(match.group(1))
    return number if math.isfinite(number) and number > 0 else None


def resolve_height(row, config):
    for field, scale in (("height", 1.0), ("building:levels", config["level_height_m"])):
        number = positive_number(row.get(field), allow_m=field == "height")
        if number is not None:
            return number * scale, field
    return config["default_height_m"], "assumed_default"


def polygon_parts(geometry):
    if geometry.geom_type == "Polygon":
        return [geometry]
    if geometry.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [part for g in geometry.geoms for part in polygon_parts(g)]
    return []


def extrude_polygon(polygon, height, config):
    """Constrained triangulation preserves concavity and courtyard holes."""
    collection = shapely.constrained_delaunay_triangles(polygon)
    triangles = list(collection.geoms)
    if not triangles:
        raise ValueError("Triangulation returned no faces")
    total = sum(t.area for t in triangles)
    tolerance = config["geometry_area_relative_tolerance"]
    if not math.isclose(total, polygon.area, rel_tol=tolerance, abs_tol=config["minimum_footprint_area_m2"]):
        raise ValueError("Triangulation does not cover the footprint area")
    if any(not polygon.covers(t) for t in triangles):
        raise ValueError("A roof triangle crosses a footprint boundary or courtyard")
    vertices, faces, lookup = [], [], {}
    for triangle in triangles:
        face = []
        for xy in list(triangle.exterior.coords)[:-1]:
            key = tuple(xy[:2])
            if key not in lookup:
                lookup[key] = len(vertices); vertices.append(key)
            face.append(lookup[key])
        if len(face) != 3:
            raise ValueError("Non-triangular output from constrained triangulation")
        coords = np.asarray([vertices[i] for i in face])
        cross = (coords[1, 0] - coords[0, 0]) * (coords[2, 1] - coords[0, 1]) - (coords[1, 1] - coords[0, 1]) * (coords[2, 0] - coords[0, 0])
        if cross < 0:
            face.reverse()
        faces.append(face)
    mesh = trimesh.creation.extrude_triangulation(np.asarray(vertices), np.asarray(faces), height)
    # PLY/Mitsuba positions use float32. Validate that representation too,
    # so a small edge cannot silently collapse only after export.
    mesh.vertices = np.asarray(mesh.vertices, dtype=np.float32).astype(np.float64)
    if not mesh.is_watertight or not mesh.is_winding_consistent:
        raise ValueError("Extruded mesh is not a closed consistently oriented volume")
    if not np.isfinite(mesh.vertices).all() or np.any(mesh.area_faces <= config["minimum_triangle_area_m2"]):
        raise ValueError("Extruded mesh has nonfinite vertices or degenerate triangles")
    if not math.isclose(mesh.volume, polygon.area * height, rel_tol=tolerance):
        raise ValueError("Extruded mesh volume differs from area x height")
    return mesh


def write_xml(mesh_names, output, config):
    root = ET.Element("scene", version="2.1.0")
    for name, material in (("building_material", config["building_material"]), ("ground_material", config["ground_material"])):
        bsdf = ET.SubElement(root, "bsdf", type="itu-radio-material", id=name)
        ET.SubElement(bsdf, "string", name="type", value=material)
        ET.SubElement(bsdf, "float", name="thickness", value=str(config["material_thickness_m"]))
    for name in [*mesh_names, "ground"]:
        shape = ET.SubElement(root, "shape", type="ply", id="mesh-" + name)
        ET.SubElement(shape, "string", name="filename", value=f"meshes/{name}.ply")
        ET.SubElement(shape, "boolean", name="face_normals", value="true")
        ET.SubElement(shape, "ref", id="ground_material" if name == "ground" else "building_material", name="bsdf")
    ET.indent(root)
    ET.ElementTree(root).write(output / "scene.xml", encoding="utf-8", xml_declaration=True)


def build_scene(input_file, output, epsg, origin, config):
    """One accepted source feature -> one mesh object, plus one ground object."""
    if not input_file.is_file():
        raise FileNotFoundError(f"Real source is required: {input_file}")
    for key in ("side_m", "level_height_m", "default_height_m", "frequency_hz", "material_thickness_m"):
        if not math.isfinite(config[key]) or config[key] <= 0:
            raise ValueError(f"Invalid positive setting: {key}")
    if config["ground_z_m"] != 0:
        raise ValueError("This stage explicitly uses local ground Z=0")
    if len(origin) != 2 or not np.isfinite(origin).all():
        raise ValueError("A finite explicit metric origin is required")
    source = gpd.read_file(input_file)
    if source.crs is None:
        raise ValueError("Input CRS missing; do not guess")
    metric = source.to_crs(epsg)
    if not metric.crs.is_projected or any(axis.unit_name != "metre" for axis in metric.crs.axis_info):
        raise ValueError("Target CRS must use projected metres")
    # Import RT before XML parsing registers the actual installed Mitsuba plugin.
    import sionna.rt as rt
    itu_module = inspect.getmodule(rt.ITURadioMaterial)
    available = list(itu_module.ITU_MATERIALS_PROPERTIES)
    for material in (config["building_material"], config["ground_material"]):
        if material not in available:
            raise ValueError(f"ITU material absent from installed version: {material}")
    if output.exists():
        if not output.is_dir():
            raise ValueError("Output path is not a directory")
        # Preserve the complete previous result before any replacement.
        backup = output.with_name(output.name + "_backup_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
        shutil.copytree(output, backup)
    output.mkdir(parents=True, exist_ok=True)
    (output / "meshes").mkdir(exist_ok=True)
    half = config["side_m"] / 2
    bounds = box(-half, -half, half, half)
    records, discarded, names = [], [], []
    for position, (_, row) in enumerate(metric.iterrows()):
        record = {"source_row": position, "osm_element": str(row.get("element", "not_provided")),
                  "osm_id": str(row.get("id", "not_provided"))}
        geometry = row.geometry
        reason = None
        if str(row.get("building", "")).lower() == "no":
            reason = "building=no"
        elif geometry is None or geometry.is_empty:
            reason = "empty_geometry"
        elif geometry.geom_type not in ("Polygon", "MultiPolygon"):
            reason = "nonpolygon_geometry"
        elif not np.isfinite(shapely.get_coordinates(geometry)).all():
            reason = "nonfinite_coordinates"
        elif not geometry.is_valid:
            reason = "invalid_polygon_no_automatic_repair"
        elif geometry.area <= config["minimum_footprint_area_m2"]:
            reason = "degenerate_footprint"
        if reason:
            discarded.append(record | {"reason": reason}); continue
        local = translate(geometry, xoff=-origin[0], yoff=-origin[1])
        cropped = local.intersection(bounds)
        parts = polygon_parts(cropped)
        if not parts or sum(p.area for p in parts) <= config["minimum_footprint_area_m2"]:
            discarded.append(record | {"reason": "outside_square_or_zero_area_intersection"}); continue
        height, height_source = resolve_height(row, config)
        if not math.isfinite(height) or height <= 0:
            raise ValueError("Height resolution failed positivity check")
        try:
            meshes = [extrude_polygon(p, height, config) for p in parts]
            mesh = trimesh.util.concatenate(meshes)
        except ValueError as exc:
            discarded.append(record | {"reason": "mesh_validation_failed", "detail": str(exc)}); continue
        name = f"building_{position:06d}"
        mesh.export(output / "meshes" / (name + ".ply"), file_type="ply")
        names.append(name)
        records.append(record | {"name": name, "height_m": height, "height_source": height_source,
                       "raw_height": str(row.get("height", "")), "raw_levels": str(row.get("building:levels", "")),
                       "clipped": not bounds.covers(local), "footprint_area_m2": float(cropped.area),
                       "parts": len(parts), "vertices": len(mesh.vertices), "triangles": len(mesh.faces)})
    if not records:
        save_json(output / "filter_report.json", {"accepted": [], "discarded": discarded})
        raise ValueError("No building survived filtering; no empty-city scene will be reported as success")
    ground = trimesh.Trimesh(vertices=[[-half, -half, 0], [half, -half, 0], [half, half, 0], [-half, half, 0]],
                             faces=[[0, 1, 2], [0, 2, 3]], process=False)
    ground.export(output / "meshes/ground.ply", file_type="ply")
    write_xml(names, output, config)
    scene = rt.load_scene(str((output / "scene.xml").resolve()), merge_shapes=False)
    scene.frequency = config["frequency_hz"]
    loaded_buildings = sorted(name for name in scene.objects if name.startswith("building_"))
    if loaded_buildings != sorted(names) or len(scene.objects) != len(names) + 1 or "ground" not in scene.objects:
        raise ValueError("Loaded object count/names differ from accepted buildings plus ground")
    bbox = scene.mi_scene.bbox()
    extents = [float(bbox.max[i] - bbox.min[i]) for i in range(3)]
    if any(abs(length - config["side_m"]) > config["extent_tolerance_m"] for length in extents[:2]):
        raise ValueError("Loaded scene dimensions do not match requested metric square")
    report = {"status": "loaded", "input": str(input_file), "input_sha256": sha256(input_file),
              "created_at_utc": datetime.now(timezone.utc).isoformat(), "epsg": epsg, "origin_utm_m": list(origin),
              "config": config, "accepted": records, "discarded": discarded,
              "discarded_by_reason": dict(Counter(row["reason"] for row in discarded)),
              "input_features": len(source), "building_objects": len(names), "total_objects_including_ground": len(scene.objects),
              "loaded_extents_m": extents, "available_itu_types": available,
              "versions": {name: metadata.version(name) for name in ("sionna-rt", "mitsuba", "drjit", "shapely", "geopandas", "trimesh")},
              "script_sha256": sha256(Path(__file__)),
              "mesh_sha256": {name: sha256(output / "meshes" / (name + ".ply")) for name in [*names, "ground"]},
              "api": {"load_scene": str(inspect.signature(rt.load_scene)), "ITURadioMaterial": str(inspect.signature(rt.ITURadioMaterial)),
                      "render": str(inspect.signature(rt.Scene.render))}}
    save_json(output / "provenance.json", report)
    print(f"Accepted buildings: {len(names)}; discarded: {len(discarded)}; ground: 1; total: {len(scene.objects)}")
    print(f"Discard reasons: {report['discarded_by_reason']}; dimensions: {extents} m")
    return scene, report


def trace_link(scene, tx_position, rx_position, config):
    import sionna.rt as rt
    scene.tx_array = rt.PlanarArray(num_rows=1, num_cols=1, pattern="iso", polarization="V")
    scene.rx_array = rt.PlanarArray(num_rows=1, num_cols=1, pattern="iso", polarization="V")
    scene.add(rt.Transmitter(name="demo_tx", position=tx_position, power_dbm=0))
    scene.add(rt.Receiver(name="demo_rx", position=rx_position))
    options = config["demo_link"]
    paths = rt.PathSolver(deterministic=True)(scene, max_depth=options["max_depth"],
            samples_per_src=options["samples_per_src"], max_num_paths_per_src=options["max_num_paths_per_src"],
            seed=options["seed"], los=True, specular_reflection=True, diffuse_reflection=False,
            refraction=False, diffraction=False, edge_diffraction=False)
    count = int(paths.valid.numpy().sum())
    return paths, {"tx_m": tx_position, "rx_m": rx_position, "valid_paths": count,
                   "note": "Diagnostic link only; zero paths is reported honestly, not silently replaced"}


def render_scene(scene, config, target, label="Scene A — assumed heights/materials"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import sionna.rt as rt
    side = config["side_m"]
    top = float(scene.mi_scene.bbox().max.z)
    camera = rt.Camera(position=[side, -side, side + top], look_at=[0, 0, top / 2])
    fig = scene.render(camera=camera, num_samples=config["render"]["num_samples"],
                       resolution=tuple(config["render"]["resolution"]), show_devices=False)
    fig.suptitle(label, fontsize=11)
    fig.savefig(target, dpi=140)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/palu/osm_buildings.geojson")
    parser.add_argument("--source-provenance", type=Path, default=ROOT / "data/palu/provenance.json")
    parser.add_argument("--output", type=Path, default=ROOT / "output/scene_A")
    parser.add_argument("--skip-render", action="store_true")
    parser.add_argument("--demo-link", action="store_true")
    args = parser.parse_args(argv)
    if not args.input.is_file() or not args.source_provenance.is_file():
        parser.error("Real OSM GeoJSON and its centre/CRS provenance are required; no synthetic fallback")
    config_path = ROOT / "data/palu/assumptions.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))["scene_A"]
    source = json.loads(args.source_provenance.read_text(encoding="utf-8"))
    if source.get("osm_buildings_sha256") != sha256(args.input):
        parser.error("Source provenance checksum does not match the GeoJSON")
    scene, report = build_scene(args.input, args.output, source["epsg"], source["origin_utm_m"], config)
    report["assumptions_sha256"] = sha256(config_path)
    report["source_provenance_sha256"] = sha256(args.source_provenance)
    if args.demo_link:
        top = float(scene.mi_scene.bbox().max.z) + config["demo_link"]["clearance_above_roofs_m"]
        x = config["side_m"] * config["demo_link"]["x_side_fraction"]
        _, report["demo_link"] = trace_link(scene, [-x, 0, top], [x, 0, top], config)
        print("Diagnostic paths:", report["demo_link"]["valid_paths"])
    if not args.skip_render:
        render_scene(scene, config, args.output / "render.png")
        report["render"] = str(args.output / "render.png")
    save_json(args.output / "provenance.json", report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
