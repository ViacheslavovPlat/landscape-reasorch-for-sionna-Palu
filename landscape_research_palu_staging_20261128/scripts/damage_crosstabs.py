"""Cross-tabulate original SHP strings; never infer a damage class."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import geopandas as gpd
import pandas as pd

def main():
    root = Path(__file__).resolve().parents[1]
    source = next((root/'data/palu/damage').rglob('*damagedBuilding.shp'))
    frame = gpd.read_file(source)
    columns = ['dmg_src_id','or_src_id','notation','det_method','dataset']
    if frame[['damage_gra',*columns]].isna().any().any():
        raise ValueError('Unexpected null: explicit null policy required; do not silently drop records')
    assert frame.damage_gra.map(lambda x: isinstance(x,str)).all()
    tables = {}
    lines = ['# Кросс-таблицы исходных значений','', 'None — исходная строка; смысл не установлен. Классы не назначались.','']
    for column in columns:
        t = pd.crosstab(frame.damage_gra,frame[column])
        assert int(t.to_numpy().sum()) == len(frame)
        tables[column] = {'columns':[str(c) for c in t.columns], 'rows':[{'damage_gra':str(i),'counts':[int(v) for v in row]} for i,row in t.iterrows()]}
        lines += ['## damage_gra × '+column,'','| damage_gra | '+' | '.join(map(str,t.columns))+' |','|---|'+'---:|'*len(t.columns)]
        lines += ['| '+str(i)+' | '+' | '.join(str(int(v)) for v in row)+' |' for i,row in t.iterrows()]
        lines += ['']
    subset=frame[(frame.damage_gra=='None') & (frame.dmg_src_id!=997)]
    counts={'None_total':int((frame.damage_gra=='None').sum()),'None_dmg_src_id_not_997':len(subset),
            'None_dmg_src_id_997':int(((frame.damage_gra=='None')&(frame.dmg_src_id==997)).sum()),
            'or_src_id_994_total':int((frame.or_src_id==994).sum()),
            'None_not_997_by_dataset':{str(k):int(v) for k,v in subset.dataset.value_counts().items()}}
    out=root/'output'/('damage_crosstabs_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir()
    result={'created_at_utc':datetime.now(timezone.utc).isoformat(),'total_records':len(frame),'tables':tables,'summary':counts,
            'inputs_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.parent.glob(source.stem+'.*')},
            'versions':{'geopandas':gpd.__version__,'pandas':pd.__version__},'class_mapping_performed':False}
    (out/'crosstabs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    lines+=['## Дополнительный счётчик','',f'None с dmg_src_id != 997: **{len(subset)}**.', '', 'Все пять таблиц независимо суммируются в '+str(len(frame))+' записей. Пропуски проверены; строка None не преобразована в NULL.']
    (out/'REPORT.md').write_text('\n'.join(lines),encoding='utf-8')
    print(out)
    print(json.dumps(counts,ensure_ascii=False))

if __name__=='__main__':
    main()
