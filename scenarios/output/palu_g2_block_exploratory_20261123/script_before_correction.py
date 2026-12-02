"""Exploratory 5x5 GEDTM block vs 1-cell ring; retain raw observations."""
from pathlib import Path
import argparse,json,sys
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
from shapely import from_wkb
from shapely.geometry import box
import pyarrow.parquet as pq
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    batch=ROOT/'output/palu_g2_batch_20261123T120103490038Z_64ddc8a3';table=pq.read_table(batch/'buildings_extraction.parquet')
    geom=[from_wkb(v) for v in table['geom'].to_pylist()];bld=gpd.GeoSeries(geom,crs=4326)
    terrain=ROOT/'output/palu_terrain_sources_20261117'
    with rasterio.open(terrain/'gedtm30_window.tif') as src,rasterio.open(terrain/'mask_window.tif') as wm:
        if src.transform!=wm.transform:raise ValueError('Mask grid mismatch')
        h=src.read(1,masked=True).astype(float).filled(np.nan)*src.scales[0]+src.offsets[0];water=wm.read(1,masked=True)
        occ=rasterize(((g,1) for g in bld),out_shape=src.shape,transform=src.transform,all_touched=False).astype(bool)
        scene=gpd.GeoSeries([box(816600,9900600,818400,9902400)],crs=32750).to_crs(4326)
        in_scene=rasterize(((g,1) for g in scene),out_shape=src.shape,transform=src.transform,all_touched=False).astype(bool)
        clean=np.isfinite(h)&~np.ma.getmaskarray(water)&(water.data!=2)&in_scene
        rows=[]
        for row in range(0,h.shape[0]-4,5):
            for col in range(0,h.shape[1]-4,5):
                if row<1 or col<1 or row+5>=h.shape[0] or col+5>=h.shape[1]:continue
                inner=(slice(row,row+5),slice(col,col+5));outer=(slice(row-1,row+6),slice(col-1,col+6))
                if not in_scene[inner].all() or not occ[inner].any():continue
                valid=clean[inner];ring=clean[outer].copy();ring[1:6,1:6]=False
                x=h[inner][valid];y=h[outer][ring]
                if not len(x) or not len(y):continue
                diff=float(np.median(x)-np.median(y));rows.append({'row':row,'col':col,'interior_n':len(x),'ring_n':len(y),'building_pixel_n':int(occ[inner].sum()),'difference_m':diff})
        vals=np.array([x['difference_m'] for x in rows]);n=len(rows)
        result={'status':'NOT EVALUATED: no agreed threshold for systematic offset and no terrain trend control','grid_block':5,'ring_width_cells':1,'nominal_block_size':'5 × 0.00025 degrees, approximately 139 m near Palu','ring_width':'1 × 0.00025 degrees, approximately 28 m near Palu; BELOW required >=30 m, exploratory only',
        'blocks':n,'positive':int((vals>0).sum()),'zero':int((vals==0).sum()),'negative':int((vals<0).sum()),'positive_fraction':float((vals>0).mean()) if n else None,'median_difference_m':float(np.median(vals)) if n else None,'sources':'batch clipped buildings and GEDTM v1.1; GEDTM water excluded; coarse pixels, slopes/confounding vegetation not controlled'}
    (args.output/'blocks.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');(args.output/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
