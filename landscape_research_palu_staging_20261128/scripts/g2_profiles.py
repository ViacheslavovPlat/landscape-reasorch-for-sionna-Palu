"""Exploratory cross sections; no heights inferred from buildings."""
from pathlib import Path
import argparse,json,sys
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.warp import transform
from shapely.geometry import box,LineString
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
    buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
    geom=buildings.geometry.union_all();region=box(817000,9901000,818000,9902000)
    # Three evenly spaced east-west transects; placement is diagnostic, not random sampling.
    ys=[9901250,9901500,9901750];x=np.linspace(817000,818000,1001)
    fig,axes=plt.subplots(3,1,figsize=(12,9),sharex=True);results=[]
    with rasterio.open(ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as d,rasterio.open(ROOT/'output/palu_C3_G2_20261117/source_dsm.tif') as s:
        for ax,y in zip(axes,ys):
            lon,lat=transform('EPSG:32750',d.crs,x.tolist(),[y]*len(x));coords=list(zip(lon,lat))
            dt=np.array([v[0] for v in d.sample(coords,masked=True)],dtype=float)*d.scales[0]+d.offsets[0]
            lon2,lat2=transform('EPSG:32750',s.crs,x.tolist(),[y]*len(x));sv=np.array([v[0] for v in s.sample(list(zip(lon2,lat2)),masked=True)],dtype=float)*s.scales[0]+s.offsets[0]
            line=LineString([(817000,y),(818000,y)]);intersection=geom.intersection(line)
            segs=list(intersection.geoms) if hasattr(intersection,'geoms') else [intersection]
            segments=[list(z.bounds)[::2] for z in segs if z.geom_type=='LineString' and z.length>0]
            for lo,hi in segments:ax.axvspan(lo-817000,hi-817000,color='gray',alpha=.25)
            ax.plot(x-817000,dt,label='GEDTM30 (scaled)');ax.plot(x-817000,sv,label='Copernicus DSM',alpha=.8)
            ax.set_ylabel('height (m)');ax.set_title('Northing '+str(y)+' m; grey = OSM footprints');ax.legend()
            results.append({'northing_m':y,'building_segments_count':len(segments),'building_segments_easting_m':segments,'source_sampling':'nearest; visual only','conclusion':'NOT EVALUATED: peak coincidence needs reproducible threshold and independent interpretation'})
    axes[-1].set_xlabel('distance east from C3 west edge (m)');fig.tight_layout();fig.savefig(a.output/'profiles.png',dpi=160);plt.close(fig)
    (a.output/'profiles.json').write_text(json.dumps(results,indent=2),encoding='utf-8');print(json.dumps(results,indent=2))
if __name__=='__main__':main()
