"""Generate and show illustrative children, not real persons or RT geometry."""
from pathlib import Path
import sys,zipfile,collections,json
import numpy as np,geopandas as gpd,rasterio,trimesh
from shapely.geometry import box
from pyproj import Transformer
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshLambertMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
from build_scene import resolve_height
RNG_SEED=20261204

def create_people():
 rng=np.random.default_rng(RNG_SEED);region=box(817000,9901000,818000,9902000);scene=box(816600,9900600,818400,9902400)
 buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z');buildings=buildings[buildings.intersects(scene)].reset_index(drop=True);index=buildings.sindex
 archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
 with zipfile.ZipFile(archive) as z:
  damage_layer=next(x for x in z.namelist() if x.endswith('_built_up_p.shp'));roads_layer=next(x for x in z.namelist() if x.endswith('_transportation_l.shp'))
 def get(layer):return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+layer).to_crs(32750)
 damage=get(damage_layer);damage=damage[damage.intersects(scene)];labels=collections.defaultdict(list)
 for row in damage.itertuples():
  hits=index.query(row.geometry,predicate='intersects')
  if len(hits)==1:labels[int(hits[0])].append(str(row.damage_gra))
 destroyed={i for i,ls in labels.items() if len(ls)==1 and ls[0]=='Destroyed'}
 roads=get(roads_layer);roads=roads[roads.intersects(region)];roads=roads[roads.geometry.length>12].reset_index(drop=True)
 if roads.empty:raise ValueError('No roads for visual figures')
 converter=Transformer.from_crs(32750,4326,always_xy=True);result=[]
 cfg={'level_height_m':3.,'default_height_m':6.}
 with rasterio.open(ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as ds,rasterio.open(ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif') as mask:
  if ds.transform!=mask.transform or ds.shape!=mask.shape:raise ValueError('Raster mismatch')
  order=rng.permutation(len(buildings));roof_ids=[]
  for i in order:
   row=buildings.iloc[i]
   if i in destroyed or str(row['id'])=='190386686' or not region.contains(row.geometry.representative_point()) or row.geometry.area<120:continue
   if i in labels and len(labels[i])!=1:continue
   p=row.geometry.representative_point();ll=converter.transform(p.x,p.y);w=next(mask.sample([ll],masked=True))[0];h=next(ds.sample([ll],masked=True))[0]
   if np.ma.is_masked(w) or int(w)!=0 or np.ma.is_masked(h):continue
   base=float(h)*ds.scales[0]+ds.offsets[0];height,_=resolve_height(row,cfg);roof_ids.append(i)
   result.append({'placement':'roof_arms_up','color_group':'boy' if len(result)%2==0 else 'girl','x_m':float(p.x-817500),'y_m':float(p.y-9901500),'z_m':base+height,'building_id':str(row.id),'angle':float(rng.uniform(0,2*np.pi))})
   if len(roof_ids)==8:break
  if len(roof_ids)<8:raise ValueError('Insufficient suitable roofs')
  attempts=0
  while len(result)<28 and attempts<2000:
   attempts+=1;line=roads.iloc[int(rng.integers(len(roads)))].geometry;pt=line.interpolate(float(rng.uniform(.1,.9)),normalized=True)
   if not region.covers(pt) or len(index.query(pt.buffer(1.0),predicate='intersects')):continue
   ll=converter.transform(pt.x,pt.y);w=next(mask.sample([ll],masked=True))[0];h=next(ds.sample([ll],masked=True))[0]
   if np.ma.is_masked(w) or int(w)!=0 or np.ma.is_masked(h):continue
   base=float(h)*ds.scales[0]+ds.offsets[0]
   result.append({'placement':'ground_lying','color_group':'boy' if len(result)%2==0 else 'girl','x_m':float(pt.x-817500),'y_m':float(pt.y-9901500),'z_m':base+.15,'angle':float(rng.uniform(0,2*np.pi))})
  if len(result)<28:raise ValueError('Insufficient road positions')
 return result

def cylinder(a,b,r):
 return trimesh.creation.cylinder(radius=r,sections=6,segment=np.stack((a,b)))
def create_shape(person):
 # Slightly exaggerated visual scale so figures can be found after zooming.
 x,y,z=person['x_m'],person['y_m'],person['z_m'];theta=person['angle'];cs,sn=np.cos(theta),np.sin(theta)
 def point(p):return np.array([x+cs*p[0]-sn*p[1],y+sn*p[0]+cs*p[1],z+p[2]])
 if person['placement']=='roof_arms_up':
  segs=[((0,0,.65),(0,0,1.3),.20),((0,0,.75),(-.22,0,.08),.09),((0,0,.75),(.22,0,.08),.09),((0,0,1.22),(-.45,0,1.8),.085),((0,0,1.22),(.45,0,1.8),.085)];head=(0,0,1.54)
 else:
  segs=[((-.32,0,.2),(.35,0,.2),.17),((-.3,0,.2),(-.75,-.18,.16),.08),((-.3,0,.2),(-.75,.18,.16),.08),((.18,0,.2),(.35,-.42,.15),.08),((.18,0,.2),(.35,.42,.15),.08)];head=(.56,0,.20)
 pieces=[cylinder(point(a),point(b),radius) for a,b,radius in segs];ball=trimesh.creation.icosphere(subdivisions=1,radius=.18);ball.apply_translation(point(head));pieces.append(ball);return trimesh.util.concatenate(pieces)

def add_people(scene):
 widget=getattr(scene,'_preview_widget',None)
 if widget is None or not hasattr(widget,'_p3s_scene'):raise RuntimeError('Unsupported preview widget')
 people=create_people();result=[];before=len(scene.objects)
 for group,color in [('boy','#3498ef'),('girl','#ed70b2')]:
  m=trimesh.util.concatenate([create_shape(p) for p in people if p['color_group']==group]);v=np.asarray(m.vertices,dtype=np.float32)[np.asarray(m.faces)].reshape(-1,3);geom=BufferGeometry(attributes={'position':BufferAttribute(array=v,normalized=False)});geom.exec_three_obj_method('computeVertexNormals');result.append(Mesh(geometry=geom,material=MeshLambertMaterial(color=color,side='DoubleSide'),name='illustrative_'+group))
 widget._p3s_scene.children=tuple(widget._p3s_scene.children)+tuple(result)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly modified')
 return result,people
