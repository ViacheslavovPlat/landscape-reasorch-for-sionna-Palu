"""Read original ZIPs, inventory SHP/standalone DBF and compare raw HDX values."""
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
import hashlib
import json
import re
import zipfile
import geopandas as gpd
import pandas as pd
import pyogrio

def scalar(v):
    if pd.isna(v): return None
    return v.item() if hasattr(v,'item') else v

def main():
    root=Path(__file__).resolve().parents[1]
    directory=root/'data/palu/ESMR317'
    hdx_path=next((root/'data/palu/damage').rglob('*damagedBuilding.shp'))
    hdx=gpd.read_file(hdx_path)
    out=root/'output'/('emsr317_inspection_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir()
    report={'created_at_utc':datetime.now(timezone.utc).isoformat(),'archives':[], 'comparison':[],
            'class_mapping_performed':False,'choose_area_run':False,
            'versions':{'geopandas':gpd.__version__,'pyogrio':pyogrio.__version__,'pandas':pd.__version__}}
    for archive in sorted(directory.glob('EMSR*.zip')):
        item={'name':archive.name,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'layers':[]}
        frames={}
        with zipfile.ZipFile(archive) as z:
            names=z.namelist(); item['members']=names
            targets=[n for n in names if n.endswith('.shp') or (n.endswith('.dbf') and n[:-4]+'.shp' not in names)]
            for name in targets:
                uri=f'/vsizip/{archive.as_posix()}/{name}'
                frame=pyogrio.read_dataframe(uri)
                frames[name]=frame
                spatial=isinstance(frame,gpd.GeoDataFrame)
                layer={'name':name,'records':len(frame),'crs':str(frame.crs) if spatial else None,
                       'bounds':frame.total_bounds.tolist() if spatial else None,
                       'geometry_types':frame.geom_type.value_counts().to_dict() if spatial else None,'fields':[]}
                prj=name[:-4]+'.prj'
                if prj in names: layer['prj_wkt']=z.read(prj).decode('utf-8',errors='replace')
                for c in frame.columns:
                    if spatial and c==frame.geometry.name: continue
                    counts=frame[c].value_counts(dropna=False)
                    layer['fields'].append({'name':c,'dtype':str(frame[c].dtype),'null_count':int(frame[c].isna().sum()),
                        'literal_None_count':int(frame[c].map(lambda v:isinstance(v,str) and v=='None').sum()),
                        'values':[{'value':scalar(v),'count':int(n)} for v,n in counts.items()]})
                if name.endswith('_source.dbf'):
                    layer['source_rows']=[{c:scalar(v) for c,v in row.items()} for _,row in frame.iterrows()]
                item['layers'].append(layer)
        built_name=next(n for n in frames if n.endswith('_built_up_p.shp'))
        built=frames[built_name]
        aoi=frames[next(n for n in frames if n.endswith('_area_of_interest_a.shp'))]
        code=re.search(r'EMSR317_(\d+)',built_name).group(1)
        old=hdx[hdx.dataset.str.startswith('EMSR317_'+code)]
        counts=lambda f:{str(k):int(v) for k,v in f.damage_gra.value_counts(dropna=False).items()}
        new_wgs=built.to_crs(hdx.crs)
        old_geom=Counter(old.geometry.to_wkb()); new_geom=Counter(new_wgs.geometry.to_wkb())
        common=[c for c in old.columns if c in built.columns and c not in ['geometry','dataset']]
        def rows(f):
            return Counter(tuple(json.dumps(scalar(v),ensure_ascii=False,default=str) for v in row) for row in f[common].itertuples(index=False,name=None))
        raw_overlap=sum((rows(old)&rows(built)).values())
        aoi_union=aoi.to_crs(built.crs).geometry.union_all()
        comparison={'code':code,'hdx_datasets':old.dataset.unique().tolist(),'original_layer':built_name,
                    'hdx_count':len(old),'original_count':len(built),'hdx_damage_gra':counts(old),'original_damage_gra':counts(built),
                    'exact_wgs84_geometry_multiset_overlap':sum((old_geom&new_geom).values()),
                    'common_attribute_fields':common,'exact_attribute_multiset_overlap_without_geometry':raw_overlap,
                    'original_points_outside_AOI':int((~built.geometry.map(aoi_union.covers)).sum()),
                    'hdx_points_outside_this_version_AOI':int((~old.to_crs(built.crs).geometry.map(aoi_union.covers)).sum())}
        report['comparison'].append(comparison); report['archives'].append(item)
        print(json.dumps(comparison,ensure_ascii=False))
    (out/'inspection.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    lines=['# Инспекция оригинальных пакетов EMSR317','','Архивы прочитаны без изменения и распаковки. Исходные строки не перекодированы; NULL отдельно от строки None.','']
    for item in report['archives']:
        lines+=['## '+item['name'],'']
        for l in item['layers']:
            lines += ['### '+l['name'],'',f"Записей: {l['records']}; геометрия: {l['geometry_types']}; CRS: {l['crs']}; границы XY: {l['bounds']}",'','| Поле | Тип | NULL | Строка None |','|---|---|---:|---:|']
            lines += [f"| {f['name']} | {f['dtype']} | {f['null_count']} | {f['literal_None_count']} |" for f in l['fields']]
            for f in l['fields']:
                if f['name'] in ['damage_gra','obj_type','det_method','notation','info'] or any(s in l['name'] for s in ['area_of_interest','image_footprint','source.dbf']):
                    lines+=['',f"**{f['name']}**: "+json.dumps(f['values'],ensure_ascii=False,default=str),'']
            if 'source_rows' in l: lines+=['','SOURCE rows:','```json',json.dumps(l['source_rows'],ensure_ascii=False,indent=2,default=str),'```','']
    lines+=['## Сравнение с HDX','', 'Точные совпадения геометрии сравниваются после перепроекции в CRS HDX без допуска. Ноль точных совпадений не доказывает геометрического различия: возможны численные погрешности проекции. Совпадение мультимножества атрибутов без геометрии не является соответствием отдельных объектов.','```json',json.dumps(report['comparison'],ensure_ascii=False,indent=2),'```']
    (out/'REPORT.md').write_text('\n'.join(lines),encoding='utf-8')
    print('OUTPUT',out)

if __name__=='__main__': main()
