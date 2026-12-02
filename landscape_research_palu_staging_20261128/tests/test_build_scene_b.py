"""Synthetic fixtures only: no invented Palu observations or source class schema."""
import importlib.util
import json
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np
import pytest
from shapely.affinity import translate
from shapely.geometry import Point, box
import trimesh

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def modules():
    sys.path.insert(0, str(SCRIPTS))
    try:
        result = []
        for name in ("build_scene", "build_scene_b"):
            spec = importlib.util.spec_from_file_location(name + "_stage3_test", SCRIPTS / f"{name}.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            result.append(mod)
        yield result
    finally:
        sys.path.remove(str(SCRIPTS))


@pytest.mark.parametrize("h,k,expected", [(9, .33, 2.97), (12, .33, 3), (.5, .33, .5),
                                          (9, .66, 3), (12, 0, None)])
def test_user_height_rule_and_zero_removal(modules, h, k, expected):
    _, b = modules
    if expected is None:
        assert b.rubble_height(h, k) is None
    else:
        assert b.rubble_height(h, k) == pytest.approx(expected)


@pytest.mark.parametrize("h,k", [(0, .33), (9, -.1), (float("nan"), .33)])
def test_invalid_height_rejected(modules, h, k):
    with pytest.raises(ValueError):
        modules[1].rubble_height(h, k)


def test_iou_not_touch_and_outside_unknown(modules):
    _, b = modules
    buildings = gpd.GeoDataFrame({"name": ["a", "b", "c"]},
        geometry=[box(0, 0, 10, 10), box(20, 0, 30, 10), box(40, 0, 50, 10)], crs=32750)
    damage = gpd.GeoDataFrame({"status": ["destroyed", "damaged", "no_damage"]},
        geometry=[box(0, 0, 10, 10), box(30, 0, 40, 10), box(40, 0, 50, 10)], crs=32750)
    zones = gpd.GeoDataFrame(geometry=[box(-1, -1, 35, 15)], crs=32750)
    rows = b.match_polygons(buildings, damage, zones)
    assert rows[0]["matched"] and rows[0]["status"] == "destroyed"
    assert not rows[1]["matched"] and rows[1]["status"] == "unknown"
    assert rows[2]["reason"] == "outside_or_partial_analysis_zone"
    assert rows[2]["status"] == "unknown"


def test_equal_ambiguous_candidates_not_resolved_arbitrarily(modules):
    _, b = modules
    buildings = gpd.GeoDataFrame({"name": ["a"]}, geometry=[box(0, 0, 10, 10)], crs=32750)
    damage = gpd.GeoDataFrame({"status": ["destroyed", "no_damage"]}, geometry=[box(0, 0, 10, 10)] * 2, crs=32750)
    zones = gpd.GeoDataFrame(geometry=[box(-1, -1, 20, 20)], crs=32750)
    result = b.match_polygons(buildings, damage, zones)[0]
    assert not result["matched"] and result["status"] == "unknown"


def test_two_buildings_one_damage_polygon_cannot_double_match(modules):
    _, b = modules
    buildings = gpd.GeoDataFrame({"name": ["a", "b"]}, geometry=[box(0, 0, 10, 10), box(10, 0, 20, 10)], crs=32750)
    damage = gpd.GeoDataFrame({"status": ["destroyed"]}, geometry=[box(0, 0, 20, 10)], crs=32750)
    zones = gpd.GeoDataFrame(geometry=[box(-1, -1, 21, 11)], crs=32750)
    assert all(not row["matched"] for row in b.match_polygons(buildings, damage, zones))


def test_point_damage_is_not_silently_buffered(modules):
    _, b = modules
    buildings = gpd.GeoDataFrame({"name": ["a"]}, geometry=[box(0, 0, 10, 10)], crs=32750)
    damage = gpd.GeoDataFrame({"status": ["destroyed"]}, geometry=[Point(5, 5)], crs=32750)
    zones = gpd.GeoDataFrame(geometry=[box(-1, -1, 21, 11)], crs=32750)
    with pytest.raises(ValueError, match="polygon geometries"):
        b.match_polygons(buildings, damage, zones)


@pytest.fixture(scope="module")
def variants(modules, tmp_path_factory):
    a, b = modules
    config = json.loads((a.ROOT / "data/palu/assumptions.json").read_text(encoding="utf-8"))
    root = tmp_path_factory.mktemp("SYNTHETIC_STAGE3_NOT_PALU")
    origin = [500000.0, 9900000.0]
    shapes = [translate(box(x, 0, x + 10, 10), xoff=origin[0], yoff=origin[1]) for x in (-80, -20, 40, 100)]
    frame = gpd.GeoDataFrame({"building": ["yes"] * 4, "element": ["way"] * 4, "id": [1, 2, 3, 4],
                             "height": ["12", "6", None, "10"]}, geometry=shapes, crs=32750)
    source = root / "SYNTHETIC_OSM.geojson"
    frame.to_crs(4326).to_file(source, driver="GeoJSON")
    _, report = a.build_scene(source, root / "A", 32750, origin, config["scene_A"])
    buildings = frame.copy()
    buildings["name"] = [record["name"] for record in report["accepted"]]
    damage = gpd.GeoDataFrame({"status": ["destroyed", "damaged", "destroyed"]}, geometry=shapes[:3], crs=32750)
    zones = gpd.GeoDataFrame(geometry=[translate(box(-250, -250, 80, 250), xoff=origin[0], yoff=origin[1])], crs=32750)
    matches = b.match_polygons(buildings, damage, zones)
    summary = b.matching_summary(matches, report, config["rubble_height"])
    results = {}
    for name, k in config["rubble_height"]["variants"].items():
        scene, result = b.build_variant(root / "A", root / name, report, matches, k,
                                        config["rubble_height"], config["rubble_material"])
        results[name] = scene, result
    b.save_json(root / "synthetic_matching_report.json", summary)
    return root, report, matches, results, summary


def test_counts_and_default_height_share(variants):
    _, _, _, results, summary = variants
    assert summary["matched"] == 3 and summary["unmatched"] == 1
    assert summary["damage_counts"] == {"destroyed": 2, "damaged": 1, "no_damage": 0, "unknown": 1}
    assert summary["destroyed_using_default_height"] == 1
    assert summary["fraction_destroyed_using_default_height"] == .5
    assert summary["B1_height_distribution_m"]["min"] == pytest.approx(2.97)
    assert summary["B1_height_distribution_m"]["max"] == 3
    for name, expected in (("B0", 2), ("B1", 4), ("B2", 4)):
        scene, report = results[name]
        assert report["building_count"] == expected
        assert len(scene.objects) == expected + 1


def test_only_matched_destroyed_heights_and_materials_change(variants):
    root, a_report, matches, results, _ = variants
    destroyed = {row["name"] for row in matches if row["status"] == "destroyed"}
    for variant in ("B1", "B2"):
        scene, report = results[variant]
        target = {row["name"]: row["rubble_height_m"] for row in report["applied"]}
        assert set(target) == destroyed
        for building in a_report["accepted"]:
            name = building["name"]
            before = trimesh.load_mesh(root / "A/meshes" / (name + ".ply"))
            after = trimesh.load_mesh(root / variant / "meshes" / (name + ".ply"))
            if name in destroyed:
                assert after.bounds[1, 2] == pytest.approx(target[name], abs=1e-6)
                assert np.array_equal(before.vertices[:, :2], after.vertices[:, :2])
                assert scene.objects[name].radio_material.name == "rubble_material"
            else:
                assert (root / "A/meshes" / (name + ".ply")).read_bytes() == (root / variant / "meshes" / (name + ".ply")).read_bytes()
                assert scene.objects[name].radio_material.name == "building_material"


def test_scene_a_not_modified(variants, modules):
    root, report, _, _, _ = variants
    for name, digest in report["mesh_sha256"].items():
        assert modules[1].sha256(root / "A/meshes" / (name + ".ply")) == digest
