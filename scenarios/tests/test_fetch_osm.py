"""Offline tests only. All geometries/coordinates below are synthetic fixtures,
not observations from Palu. No network and no writes to data/palu.
"""
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box


@pytest.fixture
def module():
    path = Path(__file__).resolve().parents[1] / "scripts/fetch_osm.py"
    spec = importlib.util.spec_from_file_location("fetch_osm_tested", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("lat,lon,expected", [(-1, 119, 32750), (-1, 120, 32751), (1, 119, 32650)])
def test_utm_zone_calculated_not_hardcoded(module, lat, lon, expected):
    assert module.utm_epsg(lat, lon) == expected


@pytest.mark.parametrize("lat,lon", [(float("nan"), 119), (-1, 181), (-81, 119)])
def test_invalid_coordinates_rejected(module, lat, lon):
    with pytest.raises(ValueError):
        module.utm_epsg(lat, lon)


def test_metric_square_and_axis_order(module):
    from pyproj import Transformer
    area = module.study_area(-1, 119, 500)
    assert area["metric"].area == pytest.approx(250000)
    west, south, east, north = area["geographic"].bounds
    assert west < 119 < east
    assert south < -1 < north
    reverse = Transformer.from_crs(area["epsg"], 4326, always_xy=True)
    lon, lat = reverse.transform(*area["origin_utm_m"])
    assert (lon, lat) == pytest.approx((119, -1))


def test_tags_areas_and_nonbuilding_filter(module):
    frame = gpd.GeoDataFrame(
        {"building": ["yes", "yes", "yes", "no", "yes"],
         "height": ["5", None, " ", "10", "2"],
         "building:levels": [None, "2", None, "1", None]},
        geometry=[box(0, 0, 10, 10), box(10, 0, 30, 10), box(30, 0, 60, 10),
                  box(60, 0, 80, 10), Point(90, 0)], crs=32750)
    footprints = module.building_footprints(frame)
    result = module.area_statistics(footprints, box(0, 0, 100, 100))
    assert result["building_count"] == 3
    assert result["with_height"] == 1
    assert result["with_building_levels"] == 1
    assert result["with_height_or_levels"] == 2
    assert result["fraction_without_height_or_levels"] == pytest.approx(1 / 3)
    assert result["full_footprint_area_m2"]["median"] == 200
    assert result["footprint_union_area_within_region_m2"] == 600
    assert result["area_without_building_footprints_fraction"] == pytest.approx(0.94)


def test_border_building_area_not_clipped_or_double_counted_in_union(module):
    frame = gpd.GeoDataFrame({"building": ["yes", "yes"]},
                            geometry=[box(-5, 0, 5, 10), box(0, 0, 10, 10)], crs=32750)
    result = module.area_statistics(frame, box(0, 0, 10, 10))
    assert result["building_count"] == 2
    assert result["full_footprint_area_m2"]["min"] == 100
    assert result["footprint_union_area_within_region_m2"] == 100


def test_empty_region_reports_zero_not_fake_buildings(module):
    empty = gpd.GeoDataFrame(geometry=[], crs=32750)
    result = module.area_statistics(empty, box(0, 0, 500, 500))
    assert result["building_count"] == 0
    assert result["full_footprint_area_m2"] is None
    assert result["fraction_without_height_or_levels"] is None
    assert result["area_without_building_footprints_fraction"] == 1


def test_explicit_time_zone_required(module):
    with pytest.raises(ValueError):
        module.parse_snapshot("2018-09-27T23:59:59")
    assert module.parse_snapshot("2018-09-28T01:59:59+02:00") == "2018-09-27T23:59:59Z"


def test_missing_centre_cannot_start_download(module, monkeypatch):
    monkeypatch.setattr(module, "download", lambda *a: pytest.fail("Network must not start"))
    with pytest.raises(SystemExit) as error:
        module.main(["--current"])
    assert error.value.code == 2


def test_offline_pipeline_preserves_tags_reuses_source_and_backs_up(module, monkeypatch, tmp_path):
    # Explicitly synthetic source, only in pytest's temporary directory.
    monkeypatch.setattr(module, "ROOT", tmp_path)
    area = module.study_area(-1, 119, 500)
    x, y = area["origin_utm_m"]
    fake = gpd.GeoDataFrame({"element": ["way"], "id": [123], "building": ["yes"],
                            "height": ["12.5"], "name": ["SYNTHETIC TEST ONLY"]},
                           geometry=[box(x - 10, y - 10, x + 10, y + 10)], crs=area["epsg"]).to_crs(4326)
    calls = []

    def fake_download(*args):
        calls.append(args)
        return fake, {"request_started_at_utc": "SYNTHETIC_TEST", "request_finished_at_utc": "SYNTHETIC_TEST"}

    monkeypatch.setattr(module, "download", fake_download)
    args = ["--lat", "-1", "--lon", "119", "--osm-date", "2018-09-27T23:59:59Z"]
    assert module.main(args) == 0
    target = tmp_path / "data/palu/osm_buildings.geojson"
    original = target.read_bytes()
    props = json.loads(original)["features"][0]["properties"]
    assert props["height"] == "12.5"
    assert props["element"] == "way" and props["id"] == 123
    assert module.main(args + ["--analysis-side-m", "250"]) == 0
    assert len(calls) == 1
    assert list((tmp_path / "output").glob("stage1_*/backup/data/palu/osm_buildings.geojson"))[0].read_bytes() == original
    provenance = json.loads((tmp_path / "data/palu/provenance.json").read_text())
    assert provenance["reused_local_source"] is True
    assert provenance["statistics"]["analysis"]["building_count"] == 1
    assert len(list((tmp_path / "output").glob("stage1_*/osm_buildings.png"))) == 2
