"""Dataset-specific source crosstabs and literal None membership, no interpretation."""
from pathlib import Path
from datetime import datetime, timezone
from itertools import combinations
import hashlib
import json
import geopandas as gpd
import pandas as pd

def main():
    root = Path(__file__).resolve().parents[1]
    data = root/'data/palu/damage'
    path = next(data.rglob('*damagedBuilding.shp'))
    frame = gpd.read_file(path)
    fields = ['damage_gra','det_method','cd_value','info']
    sets = {c:set(frame.index[frame[c].eq('None')]) for c in fields}
    intersections = []
    for n in range(1,5):
        for group in combinations(fields,n):
            intersections.append({'fields':list(group),'intersection_size':len(set.intersection(*(sets[c] for c in group)))})
    patterns = []
    for flags, group in frame.assign(**{c:frame[c].eq('None') for c in fields}).groupby(fields):
        patterns.append({'literal_None_fields':[c for c,f in zip(fields,flags) if f],'count':len(group)})
    assert sum(p['count'] for p in patterns)==len(frame)
    result = {'created_at_utc':datetime.now(timezone.utc).isoformat(),'rows':len(frame),'intersections':intersections,
              'exact_membership_patterns':patterns,'datasets':[], 'layer_literal_None_counts':[]}
    lines = ['# Проверка источников по dataset и множеств None','', 'Исходные строки сохранены; классы не назначались. Номер записи — индекс строки исходного SHP при чтении.','']
    for name, group in frame.groupby('dataset'):
        t = pd.crosstab(group.damage_gra,group.or_src_id)
        assert int(t.to_numpy().sum())==len(group)
        destroyed=group[group.damage_gra.eq('Destroyed')]
        n994=int(destroyed.or_src_id.eq(994).sum())
        rec={'dataset':name,'records':len(group),'None_count':int(group.damage_gra.eq('None').sum()),
             'Destroyed_count':len(destroyed),'Destroyed_or_src_id_994':n994,
             'Destroyed_or_src_id_not_994':int(destroyed.or_src_id.ne(994).sum()),
             'fraction_994_among_Destroyed':n994/len(destroyed) if len(destroyed) else None,
             'source_codes':[int(c) for c in t.columns],
             'crosstab':{str(i):[int(v) for v in row] for i,row in t.iterrows()}}
        result['datasets'].append(rec)
        lines+=['## '+name,'','| damage_gra | '+' | '.join(map(str,t.columns))+' |','|---|'+'---:|'*len(t.columns)]
        lines+=['| '+str(i)+' | '+' | '.join(str(int(v)) for v in row)+' |' for i,row in t.iterrows()]
        fraction='не определена (Destroyed=0)' if not len(destroyed) else f'{100*n994/len(destroyed):.4f}% ({n994}/{len(destroyed)})'
        lines+=['',f"Доля 994 среди Destroyed: **{fraction}**; Destroyed с or_src_id != 994: **{rec['Destroyed_or_src_id_not_994']}**.",'']
    lines+=['## Пересечения множеств буквальной строки None','','| Поля | Размер пересечения |','|---|---:|']
    lines+=['| '+' ∩ '.join(r['fields'])+' | '+str(r['intersection_size'])+' |' for r in intersections]
    lines+=['','## Точные комбинации принадлежности','','В каждом столбце-поле строки из следующей таблицы None присутствует только в перечисленных полях из четырёх; в остальных — другое значение.','','| Только в полях | Записей |','|---|---:|']
    lines+=['| '+(', '.join(r['literal_None_fields']) or 'ни в одном')+' | '+str(r['count'])+' |' for r in patterns]
    for shp in sorted(data.rglob('*.shp')):
        layer=gpd.read_file(shp)
        counts={c:int(layer[c].map(lambda v:isinstance(v,str) and v=='None').sum()) for c in layer.columns if c!=layer.geometry.name}
        result['layer_literal_None_counts'].append({'path':str(shp),'field_counts':counts})
    result['datasets_with_None']=[r['dataset'] for r in result['datasets'] if r['None_count']>0]
    result['datasets_without_None']=[r['dataset'] for r in result['datasets'] if r['None_count']==0]
    for key in ['datasets_with_None','datasets_without_None']:
        lines+=['','## '+key,'']+[ '- '+name for name in result[key]]
    result['input_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in path.parent.glob(path.stem+'.*')}
    result['versions']={'geopandas':gpd.__version__,'pandas':pd.__version__}
    out=root/'output'/('damage_sets_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir()
    (out/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'REPORT.md').write_text('\n'.join(lines),encoding='utf-8')
    print(out)
    print(json.dumps({k:result[k] for k in ['intersections','exact_membership_patterns','datasets_without_None','layer_literal_None_counts']},ensure_ascii=False))
    print(json.dumps([{k:v for k,v in r.items() if k not in ['crosstab','source_codes']} for r in result['datasets']],ensure_ascii=False))

if __name__=='__main__':
    main()
