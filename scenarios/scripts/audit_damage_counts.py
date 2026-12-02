"""Audit raw labels and hex counts; no damage mapping or OSM matching. JSON only."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import itertools
import json
import shutil
import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]

def main():
    data = ROOT / 'data/palu/damage'
    points_path = next(data.rglob('sul_affd_bldg_pt_s1_copernicus_damagedBuilding.shp'))
    hex_path = next(data.rglob('sul_affd_bldg_py_s1_copernicus_damaged_destroyed_hexgrid.shp'))
    points, cells = gpd.read_file(points_path), gpd.read_file(hex_path)
    assert points.crs == cells.crs
    assert points.damage_gra.map(lambda x: isinstance(x, str)).all()
    labels = sorted(points.damage_gra.unique().tolist())
    out = ROOT / 'output' / ('damage_audit_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir()
    frequencies = {c: {str(k): int(v) for k,v in points[c].value_counts(dropna=False).items()}
                   for c in ['det_method','obj_type','notation','info','damage_gra','dataset']}
    datasets = []
    hulls = []
    for name, group in points.groupby('dataset'):
        datasets.append({'dataset':name,'count':len(group),'bounds_lon_lat':group.total_bounds.tolist()})
        hulls.append({'dataset':name,'status':'ПРИБЛИЖЕНИЕ; convex hull of observations, not analysis AOI',
                      'geometry':group.geometry.union_all().convex_hull})
    gpd.GeoDataFrame(hulls,crs=points.crs).to_file(out/'approximate_point_hulls.geojson',driver='GeoJSON')
    # Compare strict interior with boundary-inclusive counts; do not silently assign shared boundaries.
    reports = {}
    for predicate in ['within','intersects']:
        joined = gpd.sjoin(points[['damage_gra','geometry']],cells[['id','geometry']],how='inner',predicate=predicate)
        table = joined.groupby(['index_right','damage_gra']).size().unstack(fill_value=0).reindex(index=cells.index,columns=labels,fill_value=0).fillna(0).astype(int)
        combinations = []
        for n in range(len(labels)+1):
            for subset in itertools.combinations(labels,n):
                predicted = table[list(subset)].sum(axis=1)
                delta = predicted - cells.NUMPOINTS
                combinations.append({'labels':list(subset),'matching_cells':int((delta==0).sum()),
                                     'max_abs_error':int(delta.abs().max()),'sum_abs_error':int(delta.abs().sum())})
        combinations.sort(key=lambda x:(-x['matching_cells'],x['sum_abs_error']))
        reports[predicate] = {'joined_rows':len(joined),'unique_points':int(joined.index.nunique()),
                             'multiply_assigned_points':int((joined.index.value_counts()>1).sum()),
                             'combinations':combinations,
                             'cells':[{'id':int(cells.loc[i,'id']),'NUMPOINTS':int(cells.loc[i,'NUMPOINTS']),
                                       'raw_label_counts':{k:int(v) for k,v in row.items()}} for i,row in table.iterrows()]}
    result = {'created_at_utc':datetime.now(timezone.utc).isoformat(),'raw_string_labels_preserved':True,
              'None_display':'None (оценка: видимых повреждений нет); интерпретация не подтверждена для каждой точки',
              'frequencies':frequencies,'datasets':datasets,'hex_test':reports,
              'inputs_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for shp in [points_path,hex_path] for p in shp.parent.glob(shp.stem+'.*')}}
    (out/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    text = ['\n\n## Дополнение: частоты, охват dataset и проверка NUMPOINTS','',str(out),'']
    for col, counts in frequencies.items():
        text += ['### '+col,'','| Исходная строка | Записей |','|---|---:|']
        text += [f'| `{k}` | {v} |' for k,v in counts.items()]
        text += ['']
    text += ['### Границы точек каждого dataset — ПРИБЛИЖЕНИЕ, не зона анализа','','X=долгота, Y=широта, градусы WGS84. Выпуклая оболочка точек сохранена отдельно; она может перекрывать неанализированные промежутки.','','| dataset | Точек | min X | min Y | max X | max Y |','|---|---:|---:|---:|---:|---:|']
    text += ['| '+d['dataset']+' | '+str(d['count'])+' | '+' | '.join(f'{v:.9f}' for v in d['bounds_lon_lat'])+' |' for d in datasets]
    for pred, report in reports.items():
        text += ['',f'### NUMPOINTS: {pred}', '',f"Уникальных точек в ячейках: {report['unique_points']}; с несколькими ячейками: {report['multiply_assigned_points']}.", 'Проверены все 16 подмножеств четырёх исходных строковых значений; точное равенство целых счётчиков без допуска.', '', '| Комбинация исходных строк | Совпало из 118 | Сумма абсолютных ошибок |','|---|---:|---:|']
        text += [f"| {c['labels']} | {c['matching_cells']} | {c['sum_abs_error']} |" for c in report['combinations']]
    original = ROOT/'output/damage_inspection_20261109T121714Z/REPORT.md'
    shutil.copy2(original,out/'REPORT_before.md')
    with original.open('a',encoding='utf-8') as stream: stream.write('\n'.join(text))
    print(out)
    print(json.dumps({p:r['combinations'][0] for p,r in reports.items()},ensure_ascii=False))

if __name__ == '__main__':
    main()
