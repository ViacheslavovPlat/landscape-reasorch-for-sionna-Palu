"""Move 242 illustrative instances to distinct roofs, not radio geometry."""
from pathlib import Path
import sys,zipfile,collections
import numpy as np,geopandas as gpd,rasterio
from shapely.geometry import box
from pyproj import Transformer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
from build_scene import resolve_height
from palu_people_overlay import create_people
from palu_scattered_people_overlay import add_scattered_people
SEED=20261205;ADDITIONAL_ROOFS=242

def select_rooftops():
 region=box(816600,9900600,818400,9902400);source=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet';df=read_features(source,'2018-09-27T23:59:59Z');df=df[df.intersects(region)].reset_index(drop=True);index=df.sindex
 archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
 with zipfile.ZipFile(archive) as z: layers=[n for n in z.namelist() if n.endswith('_built_up_p.shp')]
 if len(layers)!=1:raise ValueError('Ambiguous damage layer')
 damage=gpd.read_file('/vsizip/'+archive.as_posix()+'/'+layers[0]).to_crs(32750);damage=damage[damage.intersects(region)];labels=collections.defaultdict(list)
 for row in damage.itertuples():
  hits=index.query(row.geometry,predicate='intersects')
  if len(hits)==1:labels[int(hits[0])].append(str(row.damage_gra))
 previous={p['building_id'] for p in create_people() if p['placement']=='roof_arms_up'}
 if len(previous)!=8:raise ValueError('Original roof figures not on distinct buildings')
 converter=Transformer.from_crs(32750,4326,always_xy=True);cfg={'level_height_m':3.,'default_height_m':6.};rng=np.random.default_rng(SEED);result=[]
 with rasterio.open(ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as ds,rasterio.open(ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif') as mask:
  if ds.transform!=mask.transform or ds.shape!=mask.shape:raise ValueError('Raster mismatch')
  for i in rng.permutation(len(df)):
   row=df.iloc[i];identifier=str(row['id'])
   if identifier in previous or identifier=='190386686' or row.geometry.area<25:continue
   if len(labels[i])>1 or (len(labels[i])==1 and labels[i][0]=='Destroyed'):continue
   in_scene=row.geometry.intersection(region)
   if in_scene.is_empty:continue
   p=row.geometry.representative_point()
   if not region.covers(p):continue
   # The preview builder samples the representative point of the intersection.
   basepoint=in_scene.representative_point();ll=converter.transform(basepoint.x,basepoint.y);z=next(ds.sample([ll],masked=True))[0];maskvalue=next(mask.sample([converter.transform(p.x,p.y)],masked=True))[0]
   if np.ma.is_masked(z) or np.ma.is_masked(maskvalue) or int(maskvalue)!=0:continue
   base=float(z)*ds.scales[0]+ds.offsets[0];height,source=resolve_height(row,cfg)
   result.append({'building_id':identifier,'x_m':float(p.x-817500),'y_m':float(p.y-9901500),'z_m':base+height,'building_height_m':height,'height_source':source})
   if len(result)==ADDITIONAL_ROOFS:break
 if len(result)!=ADDITIONAL_ROOFS or len({p['building_id'] for p in result})!=ADDITIONAL_ROOFS:raise ValueError('Not enough distinct roof buildings')
 return result

def add_rooftop_people(scene):
 detailed,instances,info=add_scattered_people(scene);roofs=select_rooftops();attr=instances.geometry.attributes['instanceOffset'];positions=np.asarray(attr.array,dtype=np.float32).copy()
 if len(positions)<len(roofs):raise ValueError('Insufficient instanced figures')
 positions[:len(roofs)]=np.asarray([[x['x_m'],x['y_m'],x['z_m']] for x in roofs],dtype=np.float32);attr.array=positions;attr.needsUpdate=True
 info.update({'new_roofs':len(roofs),'total_rooftop_people':len(roofs)+8,'rooftop_buildings':len(roofs)+8,'roof_selection_seed':SEED,'rooftop_building_ids':[p['building_id'] for p in roofs]})
 return detailed,instances,info
