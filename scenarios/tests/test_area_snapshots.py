"""Synthetic fixtures only, never substituted for real damage/OSM datasets."""
import importlib.util
import json
from pathlib import Path
import sys

import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon, box

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    result = []
    for name in ("choose_area", "osm_snapshots"):
        spec = importlib.util.spec_from_file_location(name + "_tested", SCRIPTS / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result.append(mod)
    return result


def test_grid_rejects_partial_cells_and_marks_outside_unknown(modules):
    choose, _ = modules
    zones = gpd.GeoDataFrame(geometry=[box(0, 0, 2500, 1000)], crs=32750)
    points = gpd.GeoDataFrame({"status": ["destroyed", "damaged", "no_damage", "no_damage"]},
                             geometry=[Point(100, 100), Point(1200, 100), Point(2200, 100), Point(2600, 100)], crs=32750)
    cells, classified, rejected = choose.candidate_grid(points, zones)
    assert len(cells) == 2
    assert cells["analysis_fraction"].tolist() == [1, 1]
    assert cells["destroyed"].sum() == 1
    assert cells["damaged"].sum() == 1
    assert classified.iloc[-1]["status"] == "unknown"
    assert not classified.iloc[-1]["inside_analysis_zone"]
    assert rejected == [{"ix": 2, "iy": 0, "analysis_fraction": 0.5}]


def test_area_fraction_near_one_does_not_admit_hole(modules):
    choose, _ = modules
    polygon = Polygon(box(0, 0, 1000, 1000).exterior.coords, [box(100, 100, 100.1, 100.1).exterior.coords])
    zones = gpd.GeoDataFrame(geometry=[polygon], crs=32750)
    points = gpd.GeoDataFrame({"status": ["destroyed"]}, geometry=[Point(10, 10)], crs=32750)
    cells, _, rejected = choose.candidate_grid(points, zones)
    assert cells.empty
    assert rejected[0]["analysis_fraction"] > 0.999


def test_border_point_counted_once(modules):
    choose, _ = modules
    zones = gpd.GeoDataFrame(geometry=[box(0, 0, 2000, 1000)], crs=32750)
    points = gpd.GeoDataFrame({"status": ["destroyed"]}, geometry=[Point(1000, 1000)], crs=32750)
    cells, _, _ = choose.candidate_grid(points, zones)
    assert cells["destroyed"].sum() == 1
    assert cells.iloc[0]["destroyed"] == 1


def test_unknown_classes_not_coerced_to_intact(modules):
    choose, _ = modules
    frame = gpd.GeoDataFrame({"observed": ["TestDestroyed", "TestPossible", None]}, geometry=[Point(0, 0)] * 3, crs=32750)
    with pytest.raises(ValueError, match="Unmapped"):
        choose.normalize_classes(frame, "observed", {"TestDestroyed": "destroyed"})
    actual = choose.normalize_classes(frame, "observed", {"TestDestroyed": "destroyed", "TestPossible": "unknown"})
    assert actual.tolist() == ["destroyed", "unknown", "unknown"]


def test_inspection_reads_actual_schema_and_detects_changes(modules, tmp_path):
    choose, _ = modules
    path = tmp_path / "SYNTHETIC_ONLY.geojson"
    frame = gpd.GeoDataFrame({"arbitrary_field": ["TEST_CLASS"]}, geometry=[Point(0, 0)], crs=4326)
    frame.to_file(path, driver="GeoJSON")
    report = choose.inspect_inputs(tmp_path)
    assert report["status"] == "fields_available"
    record = report["layers"][0]
    assert record["fields"][0]["name"] == "arbitrary_field"
    assert record["fields"][0]["sample_values"] == ["TEST_CLASS"]
    spec = {"uri": record["uri"], "layer": record["layer"]}
    assert len(choose.checked_layer(spec, report, ["Point"])) == 1
    path.write_text(path.read_text() + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        choose.checked_layer(spec, report, ["Point"])


def test_no_files_no_invented_schema(modules, tmp_path):
    choose, _ = modules
    report = choose.inspect_inputs(tmp_path)
    assert report["status"] == "awaiting_readable_source_files"
    assert report["layers"] == []


def test_end_to_end_selection_with_explicit_synthetic_mapping(modules, tmp_path):
    choose, _ = modules
    inputs = tmp_path / "SYNTHETIC_INPUTS"
    inputs.mkdir()
    points = gpd.GeoDataFrame({"test_class": ["D", "D", "A", "N"]},
                             geometry=[Point(500100, 9900100), Point(500200, 9900100),
                                       Point(501100, 9900100), Point(502100, 9900100)], crs=32750)
    zones = gpd.GeoDataFrame(geometry=[box(500000, 9900000, 504000, 9901000)], crs=32750)
    points.to_file(inputs / "test_points.gpkg", layer="test_points", driver="GPKG")
    zones.to_file(inputs / "test_zones.gpkg", layer="test_zones", driver="GPKG")
    inventory = choose.inspect_inputs(inputs)
    specs = {r["layer"]: {"uri": r["uri"], "layer": r["layer"]} for r in inventory["layers"]}
    config = {"schema_reviewed": True, "inspection_sha256": "test", "_actual_inspection_sha256": "test",
              "datasets": [{"id": "SYNTHETIC_ONLY", "source_url": "synthetic:pytest",
              "points": specs["test_points"], "zones": specs["test_zones"], "class_field": "test_class",
              "class_map": {"D": "destroyed", "A": "damaged", "N": "no_damage"}}]}
    out = tmp_path / "outputs"
    out.mkdir()
    top = choose.run_selection(config, inventory, 1000, out)
    assert len(top) == 3
    assert top.iloc[0]["destroyed"] == 2
    assert top.iloc[1]["damaged"] == 1
    assert (out / "candidates.png").exists()
    assert (out / "candidates.csv").exists()
    assert len(gpd.read_file(out / "candidates.geojson")) == 3


def test_snapshot_table_uses_matching_polygon_objects_and_height_tags(modules, monkeypatch, tmp_path):
    _, snapshots = modules
    from types import SimpleNamespace
    boundary = gpd.GeoSeries([box(500000, 9900000, 501000, 9901000)], crs=32750).to_crs(4326).iloc[0]
    frame = gpd.GeoDataFrame({"element": ["way", "way", "node"], "id": [1, 2, 3],
                             "building": ["yes", "yes", "yes"], "height": ["5", None, "3"]},
                             geometry=[box(500100, 9900100, 500110, 9900110),
                                       box(500200, 9900100, 500210, 9900110), Point(500300, 9900100)], crs=32750).to_crs(4326)
    monkeypatch.setattr(snapshots, "download", lambda *a: (frame, {"test": "SYNTHETIC"}))
    candidate = SimpleNamespace(geometry=boundary, epsg=32750, candidate_id="SYNTHETIC_ONLY")
    row, selected = snapshots.snapshot_candidate(candidate, snapshots.HISTORICAL[0], snapshots.ENDPOINT, tmp_path)
    assert row["building_count"] == 2
    assert row["height_tag_fraction"] == 0.5
    assert selected["id"].tolist() == [1, 2]


@pytest.mark.parametrize("counts,expected", [([5, 100, 101, 100, 100], 1),
                                            ([0, 0, 0, 0, 0], None),
                                            ([10, 20, 30, 40, 50], None),
                                            ([10, None, 10, 10, 10], None),
                                            ([1, 20, 50, 100, 100], None)])
def test_plateau_is_explicit_positive_suffix(modules, counts, expected):
    _, snapshots = modules
    assert snapshots.earliest_plateau(counts) == expected


def test_probe_failure_not_reported_as_no_history(modules, monkeypatch, tmp_path):
    _, snapshots = modules
    def fail(*args):
        raise TimeoutError("synthetic timeout")
    monkeypatch.setattr(snapshots, "overpass", fail)
    result = snapshots.probe_history(snapshots.ENDPOINT, tmp_path)
    assert result["status"] == "not_verified"
    assert "TimeoutError" in result["error"]
    assert result["alternative"] == snapshots.ALTERNATIVE


def test_probe_rejects_newer_timestamp(modules, monkeypatch, tmp_path):
    _, snapshots = modules
    monkeypatch.setattr(snapshots, "overpass", lambda *a: {"elements": [{"type": "node", "id": 1, "timestamp": "2020-01-01T00:00:00Z", "version": 1}]})
    assert snapshots.probe_history(snapshots.ENDPOINT, tmp_path)["status"] == "not_verified"
