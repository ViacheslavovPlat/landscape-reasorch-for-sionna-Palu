"""Explicit coastline-side hypothesis, proposed land masks, and metric-domain validation."""
import geopandas as gpd
from shapely.ops import split
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def coastal_masks(squares, aoi, coastline, points, out, accepted=False):
    # The reference comes from real geometry, not an invented coordinate.
    reference_parts = list(split(squares['C2'], coastline).geoms)
    if len(reference_parts) != 2:
        raise ValueError('C2 must be split into exactly two polygons; review coastline hypothesis')
    northern = max(reference_parts, key=lambda p: p.centroid.y)
    seed = northern.representative_point()
    regions = list(split(aoi, coastline).geoms)
    containing = [p for p in regions if p.covers(seed)]
    if len(regions) != 2 or len(containing) != 1:
        raise ValueError('AOI coastline split is ambiguous; manual mask required')
    water = containing[0]
    masks = {}; rows = []
    fig, axes = plt.subplots(1, len(squares), figsize=(16, 6))
    colors = {'Destroyed': '#b2182b', 'Damaged': '#ef8a62', 'Possibly damaged': '#6a51a3'}
    for ax, (cid, sq) in zip(axes, squares.items()):
        wet = sq.intersection(water); land = sq.difference(water)
        masks[cid] = land
        x, y, X, Y = sq.bounds
        local = points[(points.geometry.x >= x) & (points.geometry.x < X) &
                       (points.geometry.y >= y) & (points.geometry.y < Y)]
        destroyed = local[local.damage_gra.eq('Destroyed')]
        on_land = int(destroyed.geometry.map(land.covers).sum())
        rows.append({'candidate': cid, 'status': 'ГИПОТЕЗА', 'water_fraction_hypothesis': wet.area / sq.area,
                     'land_area_m2_hypothesis': land.area, 'land_area_km2_hypothesis': land.area / 1e6,
                     'destroyed_all_square': len(destroyed), 'destroyed_on_land_hypothesis': on_land,
                     'destroyed_in_water_hypothesis': len(destroyed) - on_land,
                     'destroyed_per_land_km2_hypothesis': on_land / (land.area / 1e6) if land.area else None,
                     'all_destroyed_divided_by_land_km2': len(destroyed) / (land.area / 1e6) if land.area else None})
        gpd.GeoSeries([land], crs=32750).plot(ax=ax, color='#e6e5ce')
        if not wet.is_empty:
            gpd.GeoSeries([wet], crs=32750).plot(ax=ax, color='#8cc9eb')
        gpd.GeoSeries([sq], crs=32750).boundary.plot(ax=ax, color='black')
        segment = coastline.intersection(sq)
        if not segment.is_empty:
            gpd.GeoSeries([segment], crs=32750).plot(ax=ax, color='#16678f', linewidth=2)
        for label, color in colors.items():
            subset = local[local.damage_gra.eq(label)]
            if len(subset):
                subset.plot(ax=ax, color=color, markersize=5, label=label)
        ax.set(xlim=(x, X), ylim=(y, Y), title=f'{cid}: water {wet.area / sq.area:.2%} (HYPOTHESIS)',
               xlabel='Easting (m), EPSG:32750', ylabel='Northing (m)')
        ax.ticklabel_format(useOffset=False, style='plain'); ax.tick_params(axis='x', rotation=30)
        ax.legend(fontsize=7, loc='lower right')
    fig.suptitle('07 PALU v3 — coastline-side hypothesis, original damage marks')
    fig.tight_layout(); fig.savefig(out / 'coast_all_candidates.png', dpi=160); plt.close(fig)
    gpd.GeoDataFrame({'candidate': list(masks), 'status': ['HYPOTHESIS_ACCEPTED_FOR_W0' if accepted else 'HYPOTHESIS_NOT_ACCEPTED'] * len(masks)},
                     geometry=list(masks.values()), crs=32750).to_crs(4326).to_file(out / 'land_mask_proposed.geojson', driver='GeoJSON')
    return rows, masks, {'rule': 'AOI split by BA010-Coastline; water is component containing representative point of northern C2 split polygon.',
                        'water_seed_utm_m': [seed.x, seed.y], 'aoi_split_parts': len(regions),
                        'status': 'ГИПОТЕЗА: coastline is a line, not a labelled water polygon; not a tidal or historical water reconstruction.',
                        'B0_warning': 'ГИПОТЕЗА: для прибрежной зоны B0 может быть вероятнее B1; вероятность не установлена. Причина разрушений не утверждается.'}


def load_land_mask(path, squares):
    frame = gpd.read_file(path)
    if frame.crs is None or 'candidate' not in frame:
        raise ValueError('Land mask requires CRS and candidate field')
    frame = frame.to_crs(32750)
    if set(frame.candidate) != set(squares) or frame.candidate.duplicated().any():
        raise ValueError('Land mask requires exactly one feature per candidate')
    result = {}
    for row in frame.itertuples():
        geom = row.geometry
        if geom is None or geom.is_empty or not geom.is_valid or geom.geom_type not in ['Polygon', 'MultiPolygon']:
            raise ValueError('Land mask must contain nonempty valid polygons')
        # 0.01 m2 allowance only for floating-point CRS round trips, not spatial judgement.
        if geom.difference(squares[row.candidate]).area > 0.01:
            raise ValueError('Land mask extends outside candidate')
        result[row.candidate] = geom.intersection(squares[row.candidate])
    return result


def land_sample_mask(sample_points, land_geometry):
    """Boolean selection for future radio coverage: evaluate receivers only on land.

    sample_points must have a projected metric CRS; land_geometry uses the same CRS.
    Coverage fraction = covered selected receivers / all selected receivers.
    Empty selection is undefined, never zero; radio simulation is not run here.
    """
    if sample_points.crs is None or sample_points.crs.to_epsg() != 32750:
        raise ValueError('Expected receiver sample points in EPSG:32750')
    if not sample_points.geom_type.eq('Point').all():
        raise ValueError('Expected Point receivers')
    return sample_points.geometry.map(land_geometry.covers)
