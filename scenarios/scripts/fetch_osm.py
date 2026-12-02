"""Download/cache OSM buildings, report metric areas and plot footprints. No 3D.

Coordinates and either an explicit historical date or --current are required.
OSM GeoJSON preserves complete geometries; only selection uses the study box.
The original Overpass JSON responses are retained separately by OSMnx.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import inspect
import json
import math
from pathlib import Path
import shutil
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def backup(paths, directory):
    for path in paths:
        if path.exists():
            target = directory / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def utm_epsg(lat, lon):
    """Standard UTM zones for the Palu region (special polar/Norway zones excluded)."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Latitude and longitude must be finite")
    if not (-80 <= lat <= 84 and -180 <= lon <= 180):
        raise ValueError("Coordinates outside the standard UTM latitude/longitude range")
    if lat >= 56:
        raise ValueError("This Palu tool does not implement exceptional northern UTM zones")
    zone = min(60, int(math.floor((lon + 180) / 6)) + 1)
    return (32600 if lat >= 0 else 32700) + zone


def study_area(lat, lon, side_m):
    from pyproj import Transformer
    from shapely.geometry import box
    from shapely import transform

    if not math.isfinite(side_m) or side_m <= 0:
        raise ValueError("Square side must be positive and finite")
    epsg = utm_epsg(lat, lon)
    forward = Transformer.from_crs(4326, epsg, always_xy=True)
    reverse = Transformer.from_crs(epsg, 4326, always_xy=True)
    x, y = forward.transform(lon, lat, errcheck=True)
    half = side_m / 2
    metric = box(x - half, y - half, x + half, y + half)
    geographic = transform(metric, reverse.transform, interleaved=False)
    # Square sides are UTM grid metres, not a degree-based bounding box.
    return {"epsg": epsg, "origin_utm_m": [x, y], "metric": metric,
            "geographic": geographic, "side_m": side_m}


def parse_snapshot(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("OSM snapshot must include timezone, e.g. 2018-09-27T23:59:59Z")
    if parsed > datetime.now(timezone.utc):
        raise ValueError("OSM snapshot cannot be in the future")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tag_present(frame, column):
    import pandas as pd
    if column not in frame:
        return pd.Series(False, index=frame.index, dtype=bool)
    return frame[column].notna() & frame[column].astype(str).str.strip().ne("")


def building_footprints(frame):
    """Keep valid polygon footprints; do not fabricate/repair shapes or heights."""
    polygons = frame.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
    building = tag_present(frame, "building")
    if "building" in frame:
        building &= frame["building"].astype(str).str.lower().ne("no")
    footprints = frame.loc[polygons & building].copy()
    if not footprints.empty and (not footprints.geometry.is_valid.all()
                                 or footprints.geometry.is_empty.any()):
        raise ValueError("Invalid/empty building footprint: raw data retained; no automatic repair")
    return footprints


def area_statistics(footprints, region):
    """Count OSM polygon objects intersecting a region; area is the full footprint."""
    import numpy as np
    from shapely.ops import unary_union

    selected = footprints.loc[footprints.geometry.intersects(region)].copy()
    # Touching the border with zero area does not count as coverage in this region.
    selected = selected.loc[selected.geometry.intersection(region).area > 0]
    n = len(selected)
    height, levels = tag_present(selected, "height"), tag_present(selected, "building:levels")
    both_or_either = height | levels
    values = selected.geometry.area.to_numpy(dtype=float)
    distribution = None
    if n:
        q = np.percentile(values, [0, 25, 50, 75, 100])
        counts, edges = np.histogram(values, bins=min(10, n))
        distribution = {
            "min": float(q[0]), "p25": float(q[1]), "median": float(q[2]),
            "p75": float(q[3]), "max": float(q[4]), "mean": float(np.mean(values)),
            "histogram_counts": counts.tolist(), "histogram_edges_m2": edges.tolist(),
        }
    occupied = float(unary_union(list(selected.geometry)).intersection(region).area) if n else 0.0
    region_area = float(region.area)
    return {
        "building_count": n, "with_height": int(height.sum()), "with_building_levels": int(levels.sum()),
        "with_height_or_levels": int(both_or_either.sum()),
        "without_height_or_levels": n - int(both_or_either.sum()),
        "fraction_without_height_or_levels": float((~both_or_either).mean()) if n else None,
        "full_footprint_area_m2": distribution,
        "region_area_m2": region_area, "footprint_union_area_within_region_m2": occupied,
        "area_without_building_footprints_fraction": max(0.0, 1 - occupied / region_area) if region_area else None,
        "caution": "Counts are OSM polygon objects, not verified physical buildings. Empty ground is not proof of missing OSM data. Tag presence is not validated height.",
    }


def write_geojson(frame, path):
    # No additional clipping/inference here. OSMnx itself calls make_valid;
    # untouched Overpass element records are also retained in its JSON cache.
    path.write_text(frame.to_json(na="drop", drop_id=True, to_wgs84=True), encoding="utf-8")


def load_source(path):
    import geopandas as gpd
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("type") != "FeatureCollection" or not isinstance(raw.get("features"), list):
        raise ValueError("Expected a GeoJSON FeatureCollection")
    if not raw["features"]:
        return gpd.GeoDataFrame(columns=["element", "id", "geometry"], geometry="geometry", crs=4326)
    frame = gpd.read_file(path)
    if frame.crs is None or not {"element", "id"}.issubset(frame.columns):
        raise ValueError("Source lacks CRS or original OSM identifiers")
    return frame.to_crs(4326)


def download(area, snapshot, cache):
    import geopandas as gpd
    import osmnx as ox
    from osmnx._errors import InsufficientResponseError

    old = {key: getattr(ox.settings, key) for key in
           ("cache_folder", "use_cache", "overpass_settings", "log_console", "requests_timeout")}
    try:
        ox.settings.cache_folder = cache
        ox.settings.use_cache = True
        ox.settings.log_console = True
        ox.settings.requests_timeout = 180
        ox.settings.overpass_settings = "[out:json][timeout:{timeout}]{maxsize}"
        if snapshot is not None:
            ox.settings.overpass_settings += f'[date:"{snapshot}"]'
        started = utc_now()
        try:
            frame = ox.features_from_polygon(area["geographic"], tags={"building": True}).reset_index()
        except InsufficientResponseError:
            # An empty valid server answer is different from a failed download.
            responses = [json.loads(p.read_text(encoding="utf-8")) for p in cache.glob("*.json")]
            if not responses or not all(isinstance(r.get("elements"), list)
                                        and not r["elements"] and "remark" not in r for r in responses):
                raise
            frame = gpd.GeoDataFrame(columns=["element", "id", "geometry"], geometry="geometry", crs=4326)
        responses = [json.loads(p.read_text(encoding="utf-8")) for p in cache.glob("*.json")]
        if not responses or any("remark" in r or not isinstance(r.get("elements"), list) for r in responses):
            raise ValueError("Missing/invalid raw Overpass responses; cannot verify downloaded source")
        return frame, {"request_started_at_utc": started, "request_finished_at_utc": utc_now(),
                       "osmnx_version": ox.__version__,
                       "overpass_url": ox.settings.overpass_url, "overpass_settings": ox.settings.overpass_settings}
    finally:
        for key, value in old.items():
            setattr(ox.settings, key, value)


def plot_map(footprints, area, analysis, path, snapshot):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.affinity import translate

    fig, ax = plt.subplots(figsize=(8, 8))
    try:
        x0, y0 = area["origin_utm_m"]
        if not footprints.empty:
            local = footprints.copy()
            local.geometry = local.geometry.map(lambda g: translate(g, xoff=-x0, yoff=-y0))
            local.boundary.plot(ax=ax, color="#174a6e", linewidth=0.8)
        half = analysis["side_m"] / 2
        ax.plot([-half, half, half, -half, -half], [-half, -half, half, half, -half],
                color="#c14c23", linestyle="--", label="Analysis boundary")
        extent = area["side_m"] / 2
        ax.set(xlim=(-extent, extent), ylim=(-extent, extent), aspect="equal",
               xlabel="Local easting from centre (m)", ylabel="Local northing from centre (m)",
               title=f"OSM building footprints | {snapshot or 'current snapshot'}")
        ax.grid(alpha=0.2)
        ax.legend(loc="upper right")
        fig.text(0.5, 0.015, "© OpenStreetMap contributors | ODbL | openstreetmap.org/copyright", ha="center", fontsize=8)
        fig.tight_layout(rect=(0, 0.035, 1, 1))
        fig.savefig(path, dpi=160)
    finally:
        plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lon", type=float, required=True)
    date = parser.add_mutually_exclusive_group(required=True)
    date.add_argument("--osm-date", help="Historical UTC instant, e.g. 2018-09-27T23:59:59Z")
    date.add_argument("--current", action="store_true", help="Explicitly choose current OSM, not pre-disaster data")
    parser.add_argument("--analysis-side-m", type=float, default=500)
    parser.add_argument("--geometry-buffer-m", type=float, default=0)
    parser.add_argument("--download-side-m", type=float, help="Optional larger one-time download square")
    parser.add_argument("--refresh", action="store_true", help="Back up old files and explicitly obtain a new source")
    args = parser.parse_args(argv)
    if not math.isfinite(args.geometry_buffer_m) or args.geometry_buffer_m < 0:
        parser.error("Geometry buffer must be finite and nonnegative")
    try:
        snapshot = parse_snapshot(args.osm_date) if args.osm_date else None
        analysis = study_area(args.lat, args.lon, args.analysis_side_m)
        area = study_area(args.lat, args.lon, args.analysis_side_m + 2 * args.geometry_buffer_m)
        download_side = args.download_side_m if args.download_side_m is not None else area["side_m"]
        download_area = study_area(args.lat, args.lon, download_side)
        if download_side < area["side_m"]:
            raise ValueError("Download square must contain analysis plus geometry buffer")
    except ValueError as exc:
        parser.error(str(exc))

    import geopandas as gpd
    import osmnx as ox
    from shapely.geometry import mapping

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    run = ROOT / "output" / f"stage1_{run_id}"
    run.mkdir(parents=True, exist_ok=False)
    data = ROOT / "data" / "palu"
    data.mkdir(parents=True, exist_ok=True)
    source_path, source_meta = data / "osm_buildings_source.geojson", data / "source_provenance.json"
    selected_path, provenance_path = data / "osm_buildings.geojson", data / "provenance.json"
    report = {
        "stage": 1, "started_at_utc": utc_now(), "status": "started", "parameters": vars(args),
        "source": "OpenStreetMap via OSMnx / Overpass API", "osm_snapshot_utc": snapshot,
        "attribution": "© OpenStreetMap contributors", "license_url": "https://www.openstreetmap.org/copyright",
        "versions": {n: metadata.version(n) for n in ("osmnx", "geopandas", "shapely", "pyproj", "numpy", "pandas", "matplotlib")},
        "python": sys.version, "script_sha256": sha256(Path(__file__)),
        "api_signatures": {"features_from_polygon": str(inspect.signature(ox.features_from_polygon)),
                           "to_crs": str(inspect.signature(gpd.GeoDataFrame.to_crs))},
        "epsg": area["epsg"], "utm_zone_formula": "floor((lon+180)/6)+1; south EPSG=32700+zone",
        "origin_utm_m": area["origin_utm_m"], "analysis_bounds_utm_m": list(analysis["metric"].bounds),
        "scene_bounds_utm_m": list(area["metric"].bounds),
        "local_axes": "X: UTM grid easting; Y: UTM grid northing; Z up (no heights generated)",
        "raw_geometry_policy": "Complete OSM geometries and available tags; selection by intersection, not clipping",
        "limitations": ["Historical OSM means records present at that timestamp, not verified historical ground truth",
                        "No inferred heights, damage data, 3D or radio simulation",
                        "UTM grid metres, not corrected ground distances; OSM geometry is reconstructed by OSMnx",
                        "OSMnx 2.1.1 filters null geometries and applies make_valid internally; GeoJSON is not the original Overpass response",
                        "OSM nodes and invalid/nonpolygon features are reported, not converted to invented footprints"],
    }
    try:
        backup([selected_path, provenance_path], run / "backup")
        if source_path.exists() != source_meta.exists():
            raise ValueError("Incomplete source cache: inspect source GeoJSON/provenance before continuing")
        reuse = source_path.exists() and not args.refresh
        if reuse:
            source_report = json.loads(source_meta.read_text(encoding="utf-8"))
            if (source_report["centre_lat_lon"] != [args.lat, args.lon]
                    or source_report["osm_snapshot_utc"] != snapshot
                    or source_report["download_side_m"] < download_side):
                raise ValueError("Cached source does not cover requested centre/date/extent; use --refresh explicitly")
            if sha256(source_path) != source_report["geojson_sha256"]:
                raise ValueError("Cached source checksum changed; inspect before reuse")
            raw = load_source(source_path)
        else:
            cache = data / "raw_overpass" / run_id
            cache.mkdir(parents=True, exist_ok=False)
            raw, request_info = download(download_area, snapshot, cache)
            source_report = {
                **request_info, "centre_lat_lon": [args.lat, args.lon], "osm_snapshot_utc": snapshot,
                "download_side_m": download_side, "download_polygon_wgs84": mapping(download_area["geographic"]),
                "raw_responses": [{"path": str(p), "sha256": sha256(p)} for p in sorted(cache.glob("*.json"))],
            }
            backup([source_path, source_meta], run / "backup")
            write_geojson(raw, source_path)
            source_report["geojson_sha256"] = sha256(source_path)
            save_json(source_meta, source_report)
        report["reused_local_source"] = reuse
        report["source_provenance"] = source_report
        metric = raw.to_crs(area["epsg"])
        selected = raw.loc[metric.geometry.intersects(area["metric"])].copy()
        write_geojson(selected, selected_path)
        report["osm_buildings_sha256"] = sha256(selected_path)
        metric_selected = metric.loc[selected.index]
        footprints = building_footprints(metric_selected)
        stats = {
            "raw_selected_features": len(selected), "polygon_building_features": len(footprints),
            "excluded_nonpolygon_or_building_no": len(selected) - len(footprints),
            "analysis": area_statistics(footprints, analysis["metric"]),
            "scene": area_statistics(footprints, area["metric"]),
            "buffer": area_statistics(footprints, area["metric"].difference(analysis["metric"])),
            "counting_note": "A building crossing both analysis and buffer is counted in both; regional counts are not additive",
        }
        save_json(run / "building_stats.json", stats)
        plot_map(footprints, area, analysis, run / "osm_buildings.png", snapshot)
        report["statistics"] = stats
        report["output_directory"] = str(run)
        report["status"] = "passed"
        print(f"UTM EPSG:{area['epsg']}; analysis {args.analysis_side_m:g} x {args.analysis_side_m:g} m")
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        print(f"GeoJSON: {selected_path}\nMap: {run / 'osm_buildings.png'}")
        report["finished_at_utc"] = utc_now()
        return 0
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        print(report["error"], file=sys.stderr)
        return 1
    finally:
        report["finished_at_utc"] = utc_now()
        save_json(run / "provenance.json", report)
        save_json(provenance_path, report)


if __name__ == "__main__":
    raise SystemExit(main())
