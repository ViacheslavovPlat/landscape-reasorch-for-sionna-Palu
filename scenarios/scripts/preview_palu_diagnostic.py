"""Visual diagnostic only: G1 footprints and unvalidated GEDTM. No RT scene."""
from pathlib import Path
import argparse,sys,json,hashlib
import numpy as np, geopandas as gpd,rasterio
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from rasterio.transform import xy
from shapely.geometry import box
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
 foot=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet';dem=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif'
 buildings=read_features(foot,'2018-09-27T23:59:59Z');square=box(817000,9901000,818000,9902000);buildings=buildings[buildings.intersects(square)].copy();buildings.geometry=buildings.intersection(square)
 with rasterio.open(dem) as src:
  h=src.read(1,masked=True).astype(float).filled(np.nan)*src.scales[0]+src.offsets[0];rr,cc=np.indices(h.shape);lon,lat=xy(src.transform,rr.ravel(),cc.ravel());pts=gpd.GeoSeries(gpd.points_from_xy(lon,lat),crs=src.crs).to_crs(32750);x=np.array(pts.x).reshape(h.shape)-817500;y=np.array(pts.y).reshape(h.shape)-9901500;h[(abs(x)>500)|(abs(y)>500)]=np.nan
  fig=plt.figure(figsize=(14,7),layout='constrained');ax=fig.add_subplot(121);p=ax.pcolormesh(x,y,h,shading='nearest',cmap='terrain');buildings.boundary.translate(xoff=-817500,yoff=-9901500).plot(ax=ax,color='#303030',linewidth=.35);ax.set(xlim=(-500,500),ylim=(-500,500),xlabel='Local X (m)',ylabel='Local Y (m)',title='C3: GEDTM + OSM footprints');ax.set_aspect('equal');fig.colorbar(p,ax=ax,label='GEDTM height (m)')
  a3=fig.add_subplot(122,projection='3d');a3.plot_surface(x,y,h,cmap='terrain',linewidth=0,antialiased=False);a3.set(xlabel='Local X (m)',ylabel='Local Y (m)',zlabel='Height (m)',title='GEDTM only: vertical scale exaggerated');a3.set_xlim(-500,500);a3.set_ylim(-500,500);a3.set_box_aspect((1,1,.28));a3.view_init(elev=27,azim=-59)
  fig.suptitle('PREVIEW ONLY — G2 FAIL: terrain not validated; not an RT scene',fontsize=12);out=a.output/'preview.png';fig.savefig(out,dpi=180);plt.close(fig)
  m={'status':'DIAGNOSTIC PREVIEW; G2 FAIL; not G3; no ray tracing; no scene mesh; no water or land mask','building_count_intersecting_C3':len(buildings),'display':'2D contours clipped only for map display; 3D panel terrain only; buildings have no displayed heights; all raw GEDTM cells including class 2, no physical ocean implied','C3_center_UTM50S_m':[817500,9901500],'scene_width_m':1000,'height_scale':src.scales[0],'height_offset':src.offsets[0],'source_sha256':{str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in [foot,dem]},'preview_sha256':hashlib.sha256(out.read_bytes()).hexdigest()}
  (a.output/'provenance.json').write_text(json.dumps(m,indent=2),encoding='utf8');print(json.dumps(m,indent=2))
if __name__=='__main__':main()
