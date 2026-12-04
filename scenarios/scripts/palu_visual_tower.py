"""Visual buffer outlines and hypothetical lattice tower; not a transmitter."""
from pathlib import Path
import sys,zipfile
import numpy as np,geopandas as gpd,rasterio,trimesh
from scipy.spatial import cKDTree
from shapely.geometry import Point,box
from shapely.affinity import translate
from pyproj import Transformer
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshLambertMaterial,LineSegments,LineBasicMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

WIDTH={'21120-Primary Road':8.,'21121-Secondary Road':6.,'21122-Local Road':4.,'21124-Cart Track':2.,'None':4.}

def geometry_inputs():
 boxscene=box(816600,9900600,818400,9902400);buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z');buildings=buildings[buildings.intersects(boxscene)].reset_index(drop=True)
 coast=gpd.read_file(ROOT/'output/palu_smooth_coast_20261204T160812Z_0a1910ab/coast_comparison.geojson').to_crs(32750);water=coast[coast.kind.isin(['coast_smoothed','gedtm_internal_water'])].geometry.union_all()
 archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
 with zipfile.ZipFile(archive) as z:layers=[n for n in z.namelist() if n.endswith('_transportation_l.shp')]
 if len(layers)!=1:raise ValueError('Road layer ambiguous')
 roads=gpd.read_file('/vsizip/'+archive.as_posix()+'/'+layers[0]).to_crs(32750);roads=roads[roads.intersects(boxscene)]
 if set(roads['info'].fillna('None'))-set(WIDTH):raise ValueError('Unknown road type')
 blocked=gpd.GeoSeries([row.geometry.buffer(WIDTH.get(row['info'] if row['info'] is not None else 'None')/2+2) for _,row in roads.iterrows()],crs=32750).union_all()
 return buildings,water,blocked

def choose_tower():
 buildings,water,blocked=geometry_inputs();idx=buildings.sindex;corners=[(816620,9900620),(818380,9900620),(816620,9902380),(818380,9902380)];corner_values=[]
 for x,y in corners:
  near=idx.nearest(Point(x,y),return_distance=True);corner_values.append({'x':x,'y':y,'nearest_building_m':float(near[1][0])})
 corner=max(corner_values,key=lambda c:c['nearest_building_m']);transform=Transformer.from_crs(32750,4326,always_xy=True);candidates=[]
 with rasterio.open(ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif') as mask,rasterio.open(ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as terrain:
  for x in range(816625,818376,25):
   for y in range(9900625,9902376,25):
    if 817000<=x<=818000 and 9901000<=y<=9902000:continue
    pt=Point(x,y)
    if water.intersects(pt.buffer(5)) or blocked.intersects(pt.buffer(2)):continue
    val=next(mask.sample([transform.transform(x,y)],masked=True))[0];z=next(terrain.sample([transform.transform(x,y)],masked=True))[0]
    if np.ma.is_masked(val) or int(val)!=0 or np.ma.is_masked(z):continue
    bd=float(idx.nearest(pt,return_distance=True)[1][0])
    if bd<10:continue
    distance=float(np.hypot(x-corner['x'],y-corner['y']));candidates.append((distance,-bd,x,y,float(z)*terrain.scales[0]+terrain.offsets[0]))
 if not candidates:raise ValueError('No dry buffer candidate')
 dist,neg_bd,x,y,z=min(candidates);return {'x_utm_m':x,'y_utm_m':y,'x_local_m':x-817500,'y_local_m':y-9901500,'base_z_m':z,'height_m':9.,'nearest_building_m':-neg_bd,'distance_from_distant_corner_m':dist,'distant_corner':corner,'all_corners':corner_values,'candidate_count':len(candidates),'location_status':'visual hypothesis; no actual tower or operating site confirmed'}

def beam(a,b,r):return trimesh.creation.cylinder(radius=r,sections=6,segment=np.stack((a,b)))

def add_tower_and_boundaries(scene):
 viewer=getattr(scene,'_preview_widget',None)
 if viewer is None or not hasattr(viewer,'_p3s_scene'):raise RuntimeError('Unsupported preview widget')
 t=choose_tower();x,y,z=t['x_local_m'],t['y_local_m'],t['base_z_m'];H=t['height_m'];bottom=1.5;top=.35;verts=[]
 def pt(dx,dy,h):return np.array([x+dx,y+dy,z+h],float)
 def corner(i,h):
  half=bottom+(top-bottom)*h/H;return pt((-1 if i in (0,3) else 1)*half,(-1 if i in (0,1) else 1)*half,h)
 segments=[]
 for i in range(4):segments.append(beam(corner(i,0),corner(i,H),.07))
 for k in range(7):
  h=H*k/6
  for i in range(4):segments.append(beam(corner(i,h),corner((i+1)%4,h),.045))
 for k in range(6):
  for i in range(4):segments.append(beam(corner(i,H*k/6),corner((i+1)%4,H*(k+1)/6),.035))
 combined=trimesh.util.concatenate(segments);arr=np.asarray(combined.vertices,dtype=np.float32)[np.asarray(combined.faces)].reshape(-1,3);geom=BufferGeometry(attributes={'position':BufferAttribute(array=arr,normalized=False)});geom.exec_three_obj_method('computeVertexNormals');tower=Mesh(geometry=geom,material=MeshLambertMaterial(color='#d43a30',side='DoubleSide'),name='visual_only_hypothetical_tower')
 # Boundary lines are visual floating guides at z=30m, above local ground.
 outlines=[]
 for half,color,name in [(500,'#ffe600','analysis_C3_outline'),(900,'#fc5bc1','buffer_outer_outline')]:
  coords=[(-half,-half,30),(half,-half,30),(half,half,30),(-half,half,30),(-half,-half,30)];pairs=np.asarray([v for a,b in zip(coords,coords[1:]) for v in (a,b)],np.float32);geo=BufferGeometry(attributes={'position':BufferAttribute(array=pairs,normalized=False)});outlines.append(LineSegments(geometry=geo,material=LineBasicMaterial(color=color),name=name))
 before=len(scene.objects);viewer._p3s_scene.children=tuple(viewer._p3s_scene.children)+(tower,*outlines)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly modified')
 return tower,outlines,t
