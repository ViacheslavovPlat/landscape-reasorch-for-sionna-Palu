"""Compare OSM database snapshots for data-derived candidates: always HYPOTHESIS.

No area/snapshot is selected automatically. Historical date != imagery date.
Run --probe-only before downloads; damage candidates must come from choose_area.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import geopandas as gpd
import pandas as pd
import requests

from fetch_osm import ROOT, building_footprints, download, save_json, sha256, tag_present

ENDPOINT = "https://overpass-api.de/api/interpreter"
ALTERNATIVE = "https://overpass.private.coffee/api/interpreter"
HISTORICAL = ["2018-09-27T23:59:59Z", "2018-10-10T23:59:59Z",
              "2018-10-31T23:59:59Z", "2018-12-31T23:59:59Z"]
HEADERS = {"User-Agent": "PaluSceneStudy/1.0 (local reproducible OSM history analysis)"}
DOCS = {
    "date_and_metadata": "https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_QL",
    "main_server_attic": "https://wiki.openstreetmap.org/wiki/Overpass_API",
    "alternate_server_attic": "https://overpass.private.coffee/",
    "changesets": "https://wiki.openstreetmap.org/wiki/API_v0.6",
}


def overpass(query, endpoint, folder):
    folder.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((endpoint + query).encode()).hexdigest()
    path = folder / f"{key}.json"
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
    else:
        started = datetime.now(timezone.utc).isoformat()
        response = requests.post(endpoint, data={"data": query}, headers=HEADERS, timeout=(10, 45))
        response.raise_for_status()
        payload = response.json()
        if "remark" in payload or not isinstance(payload.get("elements"), list):
            raise ValueError(f"Invalid/partial Overpass response: {payload.get('remark', 'no elements')}")
        save_json(path, payload)
        save_json(folder / f"{key}.request.json", {"query": query, "endpoint": endpoint,
                  "requested_at_utc": started, "response_sha256": sha256(path)})
    return payload


def probe_history(endpoint, out):
    """Tiny public node-ID probe, unrelated to candidate location or damage data."""
    date = HISTORICAL[0]
    record = {"endpoint": endpoint, "probe_node_id": 1, "date": date, "docs": DOCS,
              "note": "Node 1 is only a protocol probe, not a scene coordinate or Palu observation"}
    try:
        old = overpass(f'[out:json][timeout:25][date:"{date}"];node(1);out meta;', endpoint, out / "raw")
        current = overpass('[out:json][timeout:25];node(1);out meta;', endpoint, out / "raw")
        past_nodes = [n for n in old["elements"] if n.get("type") == "node" and n.get("id") == 1]
        now_nodes = [n for n in current["elements"] if n.get("type") == "node" and n.get("id") == 1]
        if len(past_nodes) != 1 or past_nodes[0].get("timestamp", "9999") > date:
            raise ValueError("Probe did not yield a historical node with timestamp <= requested date")
        record.update(status="historical_query_accepted", historical_version=past_nodes[0].get("version"),
                      historical_timestamp=past_nodes[0].get("timestamp"), osm_base=old.get("osm3s", {}))
        record["different_version_from_current"] = bool(now_nodes and now_nodes[0].get("version") != past_nodes[0].get("version"))
        record["evidence_limit"] = "If versions match, request acceptance is not by itself proof of version switching; server documentation separately declares attic support"
    except Exception as exc:
        record.update(status="not_verified", error=f"{type(exc).__name__}: {exc}",
                      alternative=ALTERNATIVE if endpoint != ALTERNATIVE else ENDPOINT)
    save_json(out / "history_probe.json", record)
    return record


def earliest_plateau(counts, relative_tolerance=0.05, min_snapshots=3):
    """Earliest stable positive suffix; a configurable heuristic, not ground truth."""
    if not 0 <= relative_tolerance < 1 or min_snapshots < 2:
        raise ValueError("Require 0<=relative_tolerance<1 and min_snapshots>=2")
    if any(value is None or value < 0 for value in counts):
        return None
    for index in range(len(counts) - min_snapshots + 1):
        tail = counts[index:]
        if max(tail) > 0 and (max(tail) - min(tail)) / max(tail) <= relative_tolerance:
            return index
    return None


def changeset_evidence(frame, date, endpoint, out, max_changesets):
    """Inspect tags and changesets of versions visible at plateau, not assumed creation edits."""
    elements = []
    for kind in ("way", "relation"):
        ids = [int(v) for v in frame.loc[frame["element"] == kind, "id"]]
        selector = "rel" if kind == "relation" else "way"
        for offset in range(0, len(ids), 100):
            group = ",".join(map(str, ids[offset:offset + 100]))
            query = f'[out:json][timeout:25][date:"{date}"];{selector}(id:{group});out meta;'
            elements.extend(overpass(query, endpoint, out / "metadata")["elements"])
    sources = []
    ids = set()
    for element in elements:
        tags = element.get("tags", {})
        sources.append({"type": element["type"], "id": element["id"], "version": element.get("version"),
                        "timestamp": element.get("timestamp"), "changeset": element.get("changeset"),
                        "source_tags": {k: v for k, v in tags.items() if k == "source" or k.startswith("source:") or k in ("imagery_used", "start_date")}})
        if element.get("changeset") is not None:
            ids.add(int(element["changeset"]))
    comments = []
    for ident in sorted(ids)[:max_changesets]:
        url = f"https://api.openstreetmap.org/api/0.6/changeset/{ident}?include_discussion=true"
        item = {"changeset": ident, "url": url}
        try:
            response = requests.get(url, headers=HEADERS, timeout=(10, 45))
            response.raise_for_status()
            root = ET.fromstring(response.content)
            changeset = root.find("changeset")
            if changeset is None:
                raise ValueError("No changeset element in response")
            item.update(status="available", created_at=changeset.get("created_at"),
                        tags={tag.get("k"): tag.get("v") for tag in changeset.findall("tag")},
                        discussion=[comment.findtext("text", "") for comment in changeset.findall("discussion/comment")])
        except Exception as exc:
            item.update(status="unavailable", error=f"{type(exc).__name__}: {exc}")
        comments.append(item)
        save_json(out / f"changeset_{ident}.json", item)
    evidence = {"status": "ГИПОТЕЗА", "snapshot": date, "object_sources": sources, "changesets": comments,
                "changesets_total": len(ids), "changesets_requested": len(comments),
                "inspection_truncated": len(ids) > max_changesets,
                "interpretation": "Source labels/comments may suggest imagery provenance but do not prove pre-disaster imagery. These are edits of versions visible at this date, not necessarily building-creation edits. No automatic pre-disaster label."}
    save_json(out / "source_evidence.json", evidence)
    return evidence


def snapshot_candidate(candidate, date, endpoint, out):
    import osmnx as ox
    out.mkdir(parents=True, exist_ok=True)
    previous = ox.settings.overpass_url
    try:
        ox.settings.overpass_url = endpoint.removesuffix("/interpreter")
        frame, request = download({"geographic": candidate.geometry}, date, out / "raw_overpass")
    finally:
        ox.settings.overpass_url = previous
    metric = frame.to_crs(int(candidate.epsg))
    footprints = building_footprints(metric)
    # OSMnx spatial selection can retain a polygon merely touching the boundary.
    boundary = gpd.GeoSeries([candidate.geometry], crs=4326).to_crs(int(candidate.epsg)).iloc[0]
    footprints = footprints.loc[footprints.geometry.intersection(boundary).area > 0]
    n = len(footprints)
    heights = tag_present(footprints, "height") | tag_present(footprints, "building:levels")
    selected = frame.loc[footprints.index]
    (out / "buildings.geojson").write_text(selected.to_json(na="drop", drop_id=True, to_wgs84=True), encoding="utf-8")
    row = {"candidate_id": candidate.candidate_id, "date": date, "building_count": n,
           "with_height_or_levels": int(heights.sum()), "height_tag_fraction": float(heights.mean()) if n else None,
           "status": "ok", "interpretation": "ГИПОТЕЗА", "request": request}
    save_json(out / "snapshot.json", row)
    return row, selected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path)
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--plateau-relative-tolerance", type=float, default=0.05)
    parser.add_argument("--plateau-min-snapshots", type=int, default=3)
    parser.add_argument("--max-changesets", type=int, default=100)
    args = parser.parse_args(argv)
    if not args.probe_only and args.candidates is None:
        parser.error("Supply actual candidates.geojson from choose_area or use --probe-only")
    if args.max_changesets < 0:
        parser.error("max-changesets must be nonnegative")
    earliest_plateau([], args.plateau_relative_tolerance, args.plateau_min_snapshots)
    now = datetime.now(timezone.utc)
    out = ROOT / "output" / ("snapshots_" + now.strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False)
    probe = probe_history(args.endpoint, out)
    print(json.dumps(probe, ensure_ascii=False, indent=2), flush=True)
    if args.probe_only:
        return 0 if probe["status"] == "historical_query_accepted" else 1
    if probe["status"] != "historical_query_accepted":
        print("Historical capability not verified. No candidate downloads; see alternative endpoint.", file=sys.stderr)
        return 1
    candidates = gpd.read_file(args.candidates).to_crs(4326)
    required = {"candidate_id", "epsg", "side_m", "analysis_fraction", "geometry"}
    if not required <= set(candidates.columns) or candidates.empty:
        raise ValueError("Invalid/empty candidate schema; require output from choose_area")
    if candidates["candidate_id"].duplicated().any() or not candidates.geometry.is_valid.all():
        raise ValueError("Duplicate candidate IDs or invalid polygons")
    dates = [*HISTORICAL, now.strftime("%Y-%m-%dT%H:%M:%SZ")]
    rows, plateaus = [], []
    for number, candidate in enumerate(candidates.itertuples(), 1):
        if candidate.analysis_fraction < 1 - 1e-12:
            raise ValueError("Candidate is not fully inside analysis zone")
        frames, current_rows = [], []
        for index, date in enumerate(dates):
            folder = out / f"candidate_{number}" / f"snapshot_{index}"
            print(f"Candidate {number}, {date}", flush=True)
            try:
                row, frame = snapshot_candidate(candidate, date, args.endpoint, folder)
            except Exception as exc:
                row = {"candidate_id": candidate.candidate_id, "date": date, "building_count": None,
                       "height_tag_fraction": None, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                frame = None
                folder.mkdir(parents=True, exist_ok=True)
                save_json(folder / "snapshot.json", row)
            rows.append(row); current_rows.append(row); frames.append(frame)
        start = earliest_plateau([r["building_count"] for r in current_rows], args.plateau_relative_tolerance, args.plateau_min_snapshots)
        plateau = {"candidate_id": candidate.candidate_id, "index": start,
                   "date": dates[start] if start is not None else None, "status": "ГИПОТЕЗА",
                   "not_selected": True}
        if start is not None:
            try:
                changeset_evidence(frames[start], dates[start], args.endpoint, out / f"candidate_{number}" / f"snapshot_{start}", args.max_changesets)
                plateau["evidence_status"] = "see_source_evidence"
            except Exception as exc:
                plateau["evidence_status"] = f"unavailable: {exc}"
        plateaus.append(plateau)
    table = pd.DataFrame([{k: v for k, v in row.items() if k != "request"} for row in rows])
    table.to_csv(out / "snapshot_comparison.csv", index=False, encoding="utf-8-sig")
    save_json(out / "comparison.json", {"rows": rows, "plateaus": plateaus})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 1, figsize=(10, 8), sharex=True)
    for ident, group in table.groupby("candidate_id", sort=False):
        axes[0].plot(range(len(dates)), group["building_count"], marker="o", label=ident)
        axes[1].plot(range(len(dates)), group["height_tag_fraction"], marker="o", label=ident)
    axes[0].set_ylabel("OSM polygon objects"); axes[1].set_ylabel("Fraction with height tags")
    axes[1].set_xticks(range(len(dates)), [d[:10] for d in dates], rotation=25)
    axes[1].set_ylim(0, 1); axes[0].legend(fontsize=7)
    axes[0].set_title("HYPOTHESIS — database snapshots, not verified pre-disaster buildings")
    for ax in axes: ax.grid(alpha=0.2)
    fig.tight_layout(); fig.savefig(out / "snapshot_comparison.png", dpi=160); plt.close(fig)
    save_json(out / "provenance.json", {"status": "awaiting_user_snapshot_choice", "parameters": vars(args) | {"candidates": str(args.candidates)},
              "dates_utc": dates, "date_only_convention": "23:59:59 UTC; today frozen at run start",
              "docs": DOCS, "probe": probe, "candidate_file_sha256": sha256(args.candidates),
              "script_sha256": sha256(Path(__file__)), "versions": {n: metadata.version(n) for n in ("osmnx", "geopandas", "shapely", "requests")},
              "plateau_definition": "Earliest suffix of at least min_snapshots with positive max count and (max-min)/max<=tolerance; zero-only or failed series never qualifies",
              "limitations": "Stable counts can hide changed IDs, post-event imagery or demolitions. No automatic historical-state claim. Changeset evidence may be incomplete."})
    print(table.to_string(index=False))
    print(f"Outputs: {out}")
    return 0 if all(row["status"] == "ok" for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
