"""Synthetic diagnostic geometries only. No downloaded or reconstructed Palu data."""
import importlib.util
import json
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np
import pytest
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, Point, Polygon, box
import trimesh

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def module():
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("build_scene_tested", SCRIPTS / "build_scene.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path.remove(str(SCRIPTS))


@pytest.fixture(scope="module")
def config(module):
    return json.loads((module.ROOT / "data/palu/assumptions.json").read_text(encoding="utf-8"))["scene_A"]


@pytest.mark.parametrize("height,levels,expected,source", [
    ("12 m", "2", 12, "height"), (None, "2", 6, "building:levels"),
    ("-1", "0", 9, "assumed_default"), ("0", "1.5", 4.5, "building:levels"),
    ("12 ft", None, 9, "assumed_default"), ("8;12", None, 9, "assumed_default"),
    (float("nan"), None, 9, "assumed_default"), ("inf", "3", 9, "building:levels"),
])
def test_positive_height_hierarchy(module, config, height, levels, expected, source):
    actual, actual_source = module.resolve_height({"height": height, "building:levels": levels}, config)
    assert actual == expected and actual > 0
    assert actual_source == source


def test_courtyard_is_not_filled(module, config):
    polygon = Polygon(box(0, 0, 20, 20).exterior.coords, [box(5, 5, 15, 15).exterior.coords])
    mesh = module.extrude_polygon(polygon, 10, config)
    assert mesh.is_watertight
    assert mesh.volume == pytest.approx(3000)
    assert np.all(mesh.area_faces > config["minimum_triangle_area_m2"])


@pytest.fixture(scope="module")
def built_scene(module, config, tmp_path_factory):
    root = tmp_path_factory.mktemp("SYNTHETIC_NOT_PALU")
    origin = [500000.0, 9900000.0]
    courtyard = Polygon(box(10, -80, 50, -30).exterior.coords, [box(20, -70, 40, -40).exterior.coords])
    concave = Polygon([(-20, -30), (0, -30), (0, -20), (-10, -20), (-10, 0), (-20, 0)])
    shapes = [box(-80, -50, -40, 10), concave, courtyard,
              MultiPolygon([box(60, 60, 80, 80), box(85, 60, 100, 80)]),
              box(-270, 40, -230, 70), box(300, 0, 310, 10), Point(0, 0),
              Polygon([(0, 0), (10, 10), (0, 10), (10, 0), (0, 0)]), box(100, 0, 110, 10)]
    frame = gpd.GeoDataFrame({"element": ["way"] * 9, "id": list(range(1, 10)),
                             "building": ["yes"] * 8 + ["no"],
                             "height": ["12", None, None, "5", "7", "5", None, "5", "5"],
                             "building:levels": [None, "2", None, None, None, None, None, None, None]},
                             geometry=[translate(g, xoff=origin[0], yoff=origin[1]) for g in shapes], crs=32750)
    path = root / "SYNTHETIC_INPUT.geojson"
    frame.to_crs(4326).to_file(path, driver="GeoJSON")
    scene, report = module.build_scene(path, root / "scene", 32750, origin, config)
    return root, scene, report


def test_filter_counts_and_loaded_objects(built_scene):
    _, scene, report = built_scene
    assert report["input_features"] == 9
    assert report["building_objects"] == 5
    assert report["total_objects_including_ground"] == 6
    assert len(scene.objects) == 6
    assert len(report["discarded"]) == 4
    assert report["discarded_by_reason"] == {
        "outside_square_or_zero_area_intersection": 1, "nonpolygon_geometry": 1,
        "invalid_polygon_no_automatic_repair": 1, "building=no": 1}
    assert all(record["height_m"] > 0 for record in report["accepted"])
    assert sum(record["clipped"] for record in report["accepted"]) == 1
    assert any(record["parts"] == 2 for record in report["accepted"])


def test_loaded_dimensions_and_no_degenerate_triangles(built_scene, config):
    root, _, report = built_scene
    assert report["loaded_extents_m"][:2] == pytest.approx([500, 500], abs=config["extent_tolerance_m"])
    for path in (root / "scene/meshes").glob("*.ply"):
        mesh = trimesh.load_mesh(path)
        assert np.isfinite(mesh.vertices).all()
        assert np.all(mesh.area_faces > config["minimum_triangle_area_m2"])
        if path.name != "ground.ply":
            assert mesh.is_watertight
            assert mesh.volume > 0


def test_sionna_link_and_render(module, built_scene, config):
    root, scene, report = built_scene
    height = max(record["height_m"] for record in report["accepted"]) + 5
    _, link = module.trace_link(scene, [-125, 0, height], [125, 0, height], config)
    assert link["valid_paths"] >= 1
    module.render_scene(scene, config, root / "SYNTHETIC_NOT_PALU_render.png",
                        label="SYNTHETIC TEST ONLY — NOT PALU")
    assert (root / "SYNTHETIC_NOT_PALU_render.png").stat().st_size > 1000
    module.save_json(root / "diagnostic_link.json", link)


def test_no_source_no_fake_scene(module, tmp_path):
    with pytest.raises(SystemExit) as result:
        module.main(["--input", str(tmp_path / "missing.geojson")])
    assert result.value.code == 2
