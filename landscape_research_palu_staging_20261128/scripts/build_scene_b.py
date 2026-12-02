"""Reviewed damage polygons -> conservative matches -> B0/B1/B2 sensitivity scenes.

No invented input schema, damage classes or missing source scene. Rubble is a
user-specified volume-inspired proxy, not a realistic pile geometry.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import inspect
import json
import math
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

import geopandas as gpd
import numpy as np
import trimesh
from shapely.ops import unary_union

from choose_area import checked_layer, normalize_classes
from fetch_osm import ROOT, save_json, sha256


def rubble_height(original_height, k, lower_m=0.5, upper_m=3.0):
    if not all(math.isfinite(x) for x in (original_height, k, lower_m, upper_m)):
        raise ValueError("Height parameters must be finite")
    if original_height <= 0 or k < 0 or lower_m <= 0 or upper_m < lower_m:
        raise ValueError("Invalid height parameters")
    return None if k == 0 else min(max(k * original_height, lower_m), upper_m)


def match_polygons(buildings, damage, zones, threshold=0.5, tie_tolerance=1e-9):
    if not 0 < threshold <= 1 or not 0 <= tie_tolerance < threshold:
        raise ValueError("Invalid IoU threshold/tie tolerance")
    if buildings.crs != damage.crs or buildings.crs != zones.crs or not buildings.crs.is_projected:
        raise ValueError("All layers must share a metric projected CRS")
    for layer in (buildings, damage, zones):
        if not layer.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
            raise ValueError("Polygon matching requires polygon geometries, not points or buffered guesses")
        if not layer.geometry.is_valid.all() or layer.geometry.is_empty.any():
            raise ValueError("Invalid polygon in matching input")
    if "status" not in damage or not set(damage["status"]) <= {"destroyed", "damaged", "no_damage", "unknown"}:
        raise ValueError("Explicit normalized damage classes required")
    area = unary_union(list(zones.geometry))
    scores, outside = {}, set()
    for i, building in enumerate(buildings.geometry):
        if not area.covers(building):
            outside.add(i); continue
        for j in damage.sindex.query(building, predicate="intersects"):
            j = int(j)
            other = damage.geometry.iloc[j]
            if not area.covers(other):
                continue
            intersection = building.intersection(other).area
            union = building.area + other.area - intersection
            score = intersection / union if union > 0 else 0.0
            if score >= threshold:
                scores[i, j] = float(score)
    by_building, by_damage = defaultdict(list), defaultdict(list)
    for (i, j), score in scores.items():
        by_building[i].append((j, score)); by_damage[j].append((i, score))

    def unique_best(values):
        if not values:
            return None
        ordered = sorted(values, key=lambda x: (-x[1], x[0]))
        if len(ordered) > 1 and ordered[0][1] - ordered[1][1] <= tie_tolerance:
            return None
        return ordered[0][0]

    rows = []
    for i, row in enumerate(buildings.itertuples()):
        record = {"name": row.name, "status": "unknown", "matched": False, "damage_row": None, "iou": None}
        if i in outside:
            record["reason"] = "outside_or_partial_analysis_zone"
        elif i not in by_building:
            record["reason"] = "no_polygon_above_iou_threshold"
        else:
            j = unique_best(by_building[i])
            if j is None or unique_best(by_damage[j]) != i:
                record["reason"] = "ambiguous_or_nonreciprocal_match"
            else:
                record.update(matched=True, damage_row=j, iou=scores[i, j],
                              status=damage.iloc[j]["status"], reason="unique_reciprocal_iou")
        rows.append(record)
    return rows


def matching_summary(matches, a_report, height_config):
    destroyed = {row["name"] for row in matches if row["matched"] and row["status"] == "destroyed"}
    original = {row["name"]: row for row in a_report["accepted"]}
    heights = [rubble_height(original[name]["height_m"], height_config["default_k"],
                             height_config["lower_m"], height_config["upper_m"]) for name in sorted(destroyed)]
    fallback = sum(original[name]["height_source"] == "assumed_default" for name in destroyed)
    origins = dict(Counter(original[name]["height_source"] for name in destroyed))
    distribution = None
    if heights:
        q = np.percentile(heights, [0, 25, 50, 75, 100])
        distribution = dict(zip(["min", "p25", "median", "p75", "max"], map(float, q)))
        distribution.update(mean=float(np.mean(heights)), values_m=heights)
    return {"building_count": len(matches), "matched": sum(row["matched"] for row in matches),
            "unmatched": sum(not row["matched"] for row in matches),
            "damage_counts": {name: sum(row["status"] == name for row in matches)
                              for name in ("destroyed", "damaged", "no_damage", "unknown")},
            "B1_height_distribution_m": distribution,
            "destroyed_height_origin_counts": origins, "destroyed_using_default_height": fallback,
            "fraction_destroyed_using_default_height": fallback / len(destroyed) if destroyed else None,
            "fraction_denominator": "matched destroyed buildings in B1, not all OSM buildings",
            "status": "DEMONSTRATION ASSUMPTIONS; no realistic rubble geometry claim"}


def build_variant(a_directory, output, a_report, matches, k, height_config, material_config):
    import sionna.rt as rt
    material = material_config["itu_type"]
    types = inspect.getmodule(rt.ITURadioMaterial).ITU_MATERIALS_PROPERTIES
    if material not in types:
        raise ValueError(f"Unknown ITU type in installed Sionna: {material}")
    if not math.isfinite(k) or k < 0:
        raise ValueError("k must be finite and nonnegative")
    original = {row["name"]: row for row in a_report["accepted"]}
    if len(original) != len(matches) or set(original) != {row["name"] for row in matches}:
        raise ValueError("Matches must reference every accepted A building exactly once")
    changed = {row["name"] for row in matches if row["matched"] and row["status"] == "destroyed"}
    for name, digest in a_report["mesh_sha256"].items():
        if sha256(a_directory / "meshes" / (name + ".ply")) != digest:
            raise ValueError(f"Scene A mesh changed after validation: {name}")
    if output.exists():
        backup = output.with_name(output.name + "_backup_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
        shutil.copytree(output, backup)
    (output / "meshes").mkdir(parents=True, exist_ok=True)
    tree = ET.parse(a_directory / "scene.xml")
    root = tree.getroot()
    material_id = material_config["scene_material_id"]
    if any(node.get("id") == material_id for node in root.findall("bsdf")):
        raise ValueError("Rubble material identifier already used in A")
    material_node = ET.Element("bsdf", type="itu-radio-material", id=material_id)
    ET.SubElement(material_node, "string", name="type", value=material)
    ET.SubElement(material_node, "float", name="thickness", value=str(material_config["thickness_m"]))
    root.insert(0, material_node)
    applied, remaining_names = [], set()
    for shape in list(root.findall("shape")):
        name = shape.get("id", "").removeprefix("mesh-")
        if name not in original and name != "ground":
            raise ValueError(f"Unexpected shape in source scene: {name}")
        filename = shape.find("string[@name='filename']")
        if filename is None or filename.get("value") != f"meshes/{name}.ply":
            raise ValueError("Source mesh reference does not match validated scene A contract")
        source_mesh = a_directory / "meshes" / (name + ".ply")
        target_mesh = output / "meshes" / (name + ".ply")
        if name in changed:
            before = original[name]["height_m"]
            after = rubble_height(before, k, height_config["lower_m"], height_config["upper_m"])
            applied.append({"name": name, "original_height_m": before, "rubble_height_m": after,
                            "original_height_source": original[name]["height_source"], "removed": after is None})
            if after is None:
                root.remove(shape); continue
            mesh = trimesh.load_mesh(source_mesh)
            if abs(mesh.bounds[0, 2]) > a_report["config"]["extent_tolerance_m"]:
                raise ValueError("Expected buildings with base Z=0")
            mesh.vertices[:, 2] *= after / before
            mesh.vertices = np.asarray(mesh.vertices, dtype=np.float32).astype(np.float64)
            if not mesh.is_watertight or np.any(mesh.area_faces <= a_report["config"]["minimum_triangle_area_m2"]):
                raise ValueError("Rubble mesh degenerate or not watertight")
            if not np.isfinite(mesh.vertices).all():
                raise ValueError("Nonfinite rubble mesh")
            if abs(float(mesh.bounds[1, 2]) - after) > a_report["config"]["extent_tolerance_m"]:
                raise ValueError("Rubble mesh does not match requested height")
            mesh.export(target_mesh, file_type="ply")
            shape.find("ref[@name='bsdf']").set("id", material_id)
        else:
            shutil.copy2(source_mesh, target_mesh)
        if name != "ground":
            remaining_names.add(name)
    ET.indent(root)
    tree.write(output / "scene.xml", encoding="utf-8", xml_declaration=True)
    scene = rt.load_scene(str((output / "scene.xml").resolve()), merge_shapes=False)
    scene.frequency = a_report["config"]["frequency_hz"]
    expected = set(original) - changed if k == 0 else set(original)
    if remaining_names != expected or set(scene.objects) != expected | {"ground"}:
        raise ValueError("Variant object counts or identities differ from contract")
    unchanged = (set(original) - changed) | {"ground"}
    for name in unchanged:
        if sha256(output / "meshes" / (name + ".ply")) != a_report["mesh_sha256"][name]:
            raise ValueError(f"Unmatched/non-destroyed object modified: {name}")
    report = {"variant": output.name, "k": k, "status": "loaded",
              "rubble_height_assumption": height_config, "rubble_material_assumption": material_config,
              "original_building_count": len(original), "building_count": len(expected),
              "total_objects_including_ground": len(scene.objects), "applied": applied,
              "unchanged_meshes_sha256_verified": sorted(unchanged), "matches": matches,
              "mesh_sha256": {name: sha256(output / "meshes" / (name + ".ply")) for name in sorted(expected | {"ground"})},
              "source_xml_sha256": sha256(a_directory / "scene.xml"), "scene_xml_sha256": sha256(output / "scene.xml"),
              "limitations": "Flat same-footprint prisms / removal, no debris shape or transport physics; material independent of height"}
    save_json(output / "provenance.json", report)
    return scene, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping", type=Path, required=True, help="Reviewed polygon schema/class mapping, not a guessed source schema")
    parser.add_argument("--inspection", type=Path, required=True)
    parser.add_argument("--scene-a", type=Path, default=ROOT / "output/scene_A")
    parser.add_argument("--output", type=Path, default=ROOT / "output/scene_B")
    parser.add_argument("--rubble-itu-type", help="Override independent material assumption; stored in run provenance")
    parser.add_argument("--base-k", type=float, help="Override baseline B1 coefficient (default from assumptions.json)")
    args = parser.parse_args(argv)
    config_path = ROOT / "data/palu/assumptions.json"
    assumptions = json.loads(config_path.read_text(encoding="utf-8"))
    height, material = dict(assumptions["rubble_height"]), dict(assumptions["rubble_material"])
    variants = dict(height["variants"])
    if args.base_k is not None:
        if args.base_k <= 0 or not math.isfinite(args.base_k): parser.error("B1 k must be positive finite")
        height["default_k"] = args.base_k; variants["B1"] = args.base_k
    if args.rubble_itu_type:
        material["itu_type"] = args.rubble_itu_type
        material["reason"] = "Explicit CLI material override; independent unmeasured debris-material assumption"
    for path in (args.mapping, args.inspection, args.scene_a / "provenance.json", args.scene_a / "scene.xml"):
        if not path.is_file(): parser.error(f"Required real input absent: {path}")
    mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
    if not mapping.get("schema_reviewed") or mapping.get("inspection_sha256") != sha256(args.inspection):
        parser.error("Show actual fields first and bind reviewed mapping to inspection checksum")
    if mapping.get("geometry_semantics") != "individual_building_footprints":
        parser.error("Damage polygons must represent individual building footprints, not analysis/damage regions")
    inspection = json.loads(args.inspection.read_text(encoding="utf-8"))
    damage = checked_layer(mapping["damage"], inspection, ["Polygon", "MultiPolygon"])
    zones = checked_layer(mapping["zones"], inspection, ["Polygon", "MultiPolygon"])
    damage["status"] = normalize_classes(damage, mapping["class_field"], mapping["class_map"])
    a_report = json.loads((args.scene_a / "provenance.json").read_text(encoding="utf-8"))
    source = Path(a_report["input"])
    if not source.is_file() or sha256(source) != a_report["input_sha256"]:
        parser.error("Original OSM file absent or changed since A")
    raw = gpd.read_file(source).to_crs(a_report["epsg"])
    buildings = gpd.GeoDataFrame({"name": [r["name"] for r in a_report["accepted"]]},
               geometry=[raw.geometry.iloc[r["source_row"]] for r in a_report["accepted"]], crs=raw.crs)
    damage, zones = damage.to_crs(raw.crs), zones.to_crs(raw.crs)
    settings = assumptions["damage_matching"]
    matches = match_polygons(buildings, damage, zones, settings["iou_threshold"], settings["tie_tolerance"])
    if args.output.exists():
        backup = args.output.with_name(args.output.name + "_backup_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
        shutil.copytree(args.output, backup)
    args.output.mkdir(parents=True, exist_ok=True)
    summary = matching_summary(matches, a_report, height)
    summary.update(matching_assumption=settings, mapping=mapping, inspection_sha256=sha256(args.inspection),
                   assumptions_sha256=sha256(config_path), scene_a_provenance_sha256=sha256(args.scene_a / "provenance.json"),
                   script_sha256=sha256(Path(__file__)), created_at_utc=datetime.now(timezone.utc).isoformat())
    save_json(args.output / "matching_report.json", summary)
    save_json(args.output / "matches.json", matches)
    with (args.output / "damage_counts.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["damage_class", "building_count"])
        writer.writerows(summary["damage_counts"].items())
    for name, k in variants.items():
        if name not in ("B0", "B1", "B2"):
            raise ValueError("Unexpected variant name")
        _, report = build_variant(args.scene_a, args.output / name, a_report, matches, k, height, material)
        print(f"{name}: {report['building_count']} buildings; {len(report['applied'])} destroyed matched")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
