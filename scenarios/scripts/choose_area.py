"""Inspect supplied damage data BEFORE assigning columns or damage classes.

--inspect reads actual vector schemas without guessing source fields.
--mapping runs only with a user-reviewed mapping tied to an inspection hash.
Sources are ranked separately: counts from overlapping products are never added.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import zipfile

import geopandas as gpd
import pandas as pd
import pyogrio
from shapely.geometry import box
from shapely.ops import unary_union

from fetch_osm import ROOT, save_json, sha256, utm_epsg

STATUSES = {"destroyed", "damaged", "no_damage", "unknown"}


def inventory(root):
    """Identify actual file contents; no archive extraction and no assumed columns."""
    items, skipped = [], []
    if not root.exists():
        return items, [{"path": str(root), "reason": "Directory absent"}]
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(parent.suffix.lower() == ".gdb" for parent in path.parents):
            continue
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                members = archive.namelist()
                targets = [n for n in members if Path(n).suffix.lower() in (".shp", ".gpkg", ".geojson", ".json", ".kml")]
                targets += sorted({n[:n.lower().index('.gdb') + 4] for n in members if '.gdb/' in n.lower()})
            if not targets:
                skipped.append({"path": str(path), "reason": "Archive contains no recognized vector entry", "members": members})
            for target in targets:
                items.append((path, f"/vsizip/{path.resolve().as_posix()}/{target}"))
        elif path.suffix.lower() in (".shp", ".gpkg", ".geojson", ".json", ".kml"):
            items.append((path, str(path.resolve())))
        elif path.suffix.lower() not in (".dbf", ".shx", ".prj", ".cpg", ".sbn", ".sbx"):
            skipped.append({"path": str(path), "reason": "Not automatically treated as vector data; manual format review needed"})
    for path in sorted(root.rglob("*.gdb")):
        if path.is_dir():
            items.append((path, str(path.resolve())))
    return items, skipped


def dataset_hash(path):
    """Include all shapefile sidecars / GDB components, not only geometry bytes."""
    if path.is_dir():
        files = sorted(p for p in path.rglob("*") if p.is_file())
    elif path.suffix.lower() == ".shp":
        files = sorted(p for p in path.parent.glob(path.stem + ".*") if p.is_file())
    else:
        files = [path]
    manifest = {str(p.relative_to(path.parent)): sha256(p) for p in files}
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return digest, manifest


def inspect_inputs(root):
    items, skipped = inventory(root)
    records = []
    for physical, uri in items:
        try:
            digest, manifest = dataset_hash(physical)
            for layer, geometry in pyogrio.list_layers(uri):
                info = pyogrio.read_info(uri, layer=str(layer), force_feature_count=True)
                frame = gpd.read_file(uri, layer=str(layer), engine="pyogrio")
                fields = []
                for name, dtype in zip(info["fields"], info["dtypes"]):
                    series = frame[str(name)]
                    counts = series.dropna().map(str).value_counts()
                    fields.append({"name": str(name), "dtype": str(dtype), "nulls": int(series.isna().sum()),
                                   "unique_count": len(counts), "sample_values": counts.index[:10].tolist(),
                                   "value_counts": {str(k): int(v) for k, v in counts.items()} if len(counts) <= 100 else None})
                records.append({"physical_path": str(physical.resolve()), "uri": uri, "layer": str(layer),
                                "driver": info["driver"], "crs": info["crs"], "geometry_type": str(geometry),
                                "feature_count": len(frame), "fields": fields,
                                "dataset_sha256": digest, "components": manifest})
        except Exception as exc:
            skipped.append({"path": uri, "reason": f"{type(exc).__name__}: {exc}"})
    return {"status": "fields_available" if records else "awaiting_readable_source_files",
            "inspected_at_utc": datetime.now(timezone.utc).isoformat(), "layers": records, "unread_or_skipped": skipped}


def checked_layer(spec, inspection, geometry_types):
    matches = [r for r in inspection["layers"] if r["uri"] == spec["uri"] and r["layer"] == spec["layer"]]
    if len(matches) != 1:
        raise ValueError("Layer must match an actually inspected URI and layer name")
    observed = matches[0]
    digest, _ = dataset_hash(Path(observed["physical_path"]))
    if digest != observed["dataset_sha256"]:
        raise ValueError("Input changed after field inspection: inspect again")
    frame = gpd.read_file(spec["uri"], layer=spec["layer"], engine="pyogrio")
    if frame.crs is None:
        raise ValueError("Missing CRS: do not guess or assign a projection")
    if frame.empty or not frame.geometry.geom_type.isin(geometry_types).all():
        raise ValueError(f"Expected nonempty layer containing only {geometry_types}")
    if not frame.geometry.is_valid.all() or frame.geometry.is_empty.any():
        raise ValueError("Invalid/empty geometry: no automatic repair in damage loader")
    return frame


def normalize_classes(points, field, mapping):
    if field not in points.columns:
        raise ValueError(f"Damage column is absent: {field}")
    if not set(mapping.values()) <= STATUSES:
        raise ValueError(f"Class mapping values must be in {sorted(STATUSES)}")
    observed = set(points[field].dropna().map(str))
    missing = observed - set(mapping)
    if missing:
        raise ValueError(f"Unmapped observed class values: {sorted(missing)}")
    # Nulls are unknown, never assumed intact.
    return points[field].map(lambda value: "unknown" if value is None or bool(pd.isna(value)) else mapping[str(value)])


def candidate_grid(points, zones, side_m=1000, max_cells=50000):
    """Fixed UTM-origin grid; only squares covered by the actual AOI union qualify."""
    if not math.isfinite(side_m) or side_m <= 0:
        raise ValueError("Grid side must be positive metres")
    if points.crs != zones.crs or not points.crs.is_projected:
        raise ValueError("Points and zones must use the same projected metric CRS")
    union = unary_union(list(zones.geometry))
    west, south, east, north = union.bounds
    ix0, iy0 = math.floor(west / side_m), math.floor(south / side_m)
    ix1, iy1 = math.ceil(east / side_m), math.ceil(north / side_m)
    if (ix1 - ix0) * (iy1 - iy0) > max_cells:
        raise ValueError("Grid too large; inspect geometry/CRS or explicitly increase max_cells")
    classified = points.copy()
    inside = classified.geometry.map(union.covers)
    classified.loc[~inside, "status"] = "unknown"
    classified["inside_analysis_zone"] = inside
    assigned = set()
    rows, rejected = [], []
    for ix in range(ix0, ix1):
        for iy in range(iy0, iy1):
            square = box(ix * side_m, iy * side_m, (ix + 1) * side_m, (iy + 1) * side_m)
            fraction = float(union.intersection(square).area / square.area)
            # Do not replace exact coverage with a rounded area threshold.
            if not union.covers(square):
                rejected.append({"ix": ix, "iy": iy, "analysis_fraction": fraction})
                continue
            indexes = [int(i) for i in classified.sindex.query(square, predicate="intersects")
                       if int(i) not in assigned]
            indexes.sort()
            assigned.update(indexes)
            counts = Counter(classified.iloc[indexes]["status"])
            rows.append({"ix": ix, "iy": iy, "analysis_fraction": fraction,
                         **{name: counts[name] for name in sorted(STATUSES)}, "geometry": square})
    candidates = gpd.GeoDataFrame(rows, geometry="geometry", crs=zones.crs) if rows else gpd.GeoDataFrame(geometry=[], crs=zones.crs)
    return candidates, classified, rejected


def run_selection(config, inspection, side_m, out):
    if not config.get("schema_reviewed"):
        raise ValueError("Show actual fields first; explicit schema_reviewed=true is required afterwards")
    if config.get("inspection_sha256") != config["_actual_inspection_sha256"]:
        raise ValueError("Mapping is not bound to the reviewed inspection report")
    all_candidates, all_zones, audits = [], [], []
    dataset_ids = [item.get("id", "") for item in config["datasets"]]
    if len(set(dataset_ids)) != len(dataset_ids) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in dataset_ids):
        raise ValueError("Dataset IDs must be unique safe filename identifiers")
    for item in config["datasets"]:
        for key in ("id", "source_url", "points", "zones", "class_field", "class_map"):
            if key not in item:
                raise ValueError(f"Missing explicit dataset setting: {key}")
        points = checked_layer(item["points"], inspection, ["Point"])
        zones = checked_layer(item["zones"], inspection, ["Polygon", "MultiPolygon"])
        points["status"] = normalize_classes(points, item["class_field"], item["class_map"])
        if item.get("point_id_field"):
            ids = points[item["point_id_field"]]
            if ids.isna().any() or ids.duplicated().any():
                raise ValueError("Point identifiers must be present and unique; resolve duplicates explicitly")
        wgs = zones.to_crs(4326)
        centre = unary_union(list(wgs.geometry)).centroid
        epsg = utm_epsg(centre.y, centre.x)
        zones, points = zones.to_crs(epsg), points.to_crs(epsg)
        candidates, classified, rejected = candidate_grid(points, zones, side_m)
        classified.to_crs(4326).to_file(out / f"{item['id']}_classified_points.geojson", driver="GeoJSON")
        audits.append({"dataset": item["id"], "epsg": epsg, "source_url": item["source_url"],
                       "outside_zone_unknown": int((~classified["inside_analysis_zone"]).sum()),
                       "eligible_cells": len(candidates), "rejected_cells": rejected})
        all_zones.append(zones.to_crs(4326))
        if not candidates.empty:
            centres = gpd.GeoSeries(candidates.geometry.centroid, crs=epsg).to_crs(4326)
            candidates["centre_lat"] = centres.y
            candidates["centre_lon"] = centres.x
            candidates["epsg"] = epsg
            candidates["side_m"] = side_m
            candidates["dataset"] = item["id"]
            candidates["candidate_id"] = [f"{item['id']}_{row.ix}_{row.iy}" for row in candidates.itertuples()]
            all_candidates.append(candidates.to_crs(4326))
    if not all_candidates:
        save_json(out / "selection_audit.json", {"datasets": audits, "status": "no_fully_contained_squares"})
        raise ValueError("No fully contained squares at this S; no partial square will be substituted")
    combined = gpd.GeoDataFrame(pd.concat(all_candidates, ignore_index=True), crs=4326)
    combined = combined.sort_values(["destroyed", "damaged", "candidate_id"], ascending=[False, False, True])
    top = combined.head(3).copy()
    combined.to_file(out / "all_candidates.geojson", driver="GeoJSON")
    top.to_file(out / "candidates.geojson", driver="GeoJSON")
    top.drop(columns="geometry").to_csv(out / "candidates.csv", index=False, encoding="utf-8-sig")
    save_json(out / "selection_audit.json", {"datasets": audits, "status": "awaiting_user_choice",
              "ranking": "destroyed descending; damaged descending; stable ID tie-break",
              "source_policy": "Separate per-source counts, no cross-source fusion; candidates can spatially overlap",
              "boundary_policy": "Grid at UTM (0,0); a point on shared cell edges assigned once to first eligible ix/iy cell"})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 9))
    epsg = int(top.iloc[0]["epsg"])
    for zone in all_zones:
        zone.to_crs(epsg).boundary.plot(ax=ax, color="grey", linewidth=0.8)
    display = top.to_crs(epsg)
    display.boundary.plot(ax=ax, color="red", linewidth=1.8)
    for rank, row in enumerate(display.itertuples(), 1):
        ax.annotate(str(rank), (row.geometry.centroid.x, row.geometry.centroid.y), fontsize=13)
    ax.set_title("Damage-based candidates — awaiting user choice")
    ax.set_xlabel("UTM easting (m)"); ax.set_ylabel("UTM northing (m)")
    ax.set_aspect("equal"); ax.grid(alpha=0.2)
    fig.tight_layout(); fig.savefig(out / "candidates.png", dpi=160); plt.close(fig)
    print(top.drop(columns="geometry").to_string(index=False))
    return top


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--input-dir", type=Path, default=ROOT / "data/palu/damage")
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--inspection", type=Path)
    parser.add_argument("--side-m", type=float, default=1000)
    args = parser.parse_args(argv)
    out = ROOT / "output" / ("area_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False)
    if args.inspect or not args.mapping:
        report = inspect_inputs(args.input_dir)
        save_json(out / "schema_inventory.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"Fields report: {out / 'schema_inventory.json'}")
        return 0
    if args.inspection is None:
        parser.error("--inspection from the field-review step is required")
    try:
        config = json.loads(args.mapping.read_text(encoding="utf-8"))
        config["_actual_inspection_sha256"] = sha256(args.inspection)
        report = json.loads(args.inspection.read_text(encoding="utf-8"))
        run_selection(config, report, args.side_m, out)
        save_json(out / "provenance.json", {"mapping": config, "side_m": args.side_m,
                  "script_sha256": sha256(Path(__file__)), "inspection": str(args.inspection),
                  "status": "awaiting_user_choice", "versions": {"geopandas": gpd.__version__, "pyogrio": pyogrio.__version__}})
        return 0
    except Exception as exc:
        save_json(out / "error.json", {"error": f"{type(exc).__name__}: {exc}"})
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
