"""Add illustrative roads to unaccepted visual scene; no radio use."""
from pathlib import Path
import sys,uuid,json,zipfile,hashlib,shutil,collections,inspect
from datetime import datetime,timezone
import numpy as np, geopandas as gpd, rasterio, shapely, trimesh
from shapely.geometry import box,Polygon
from shapely.affinity import translate
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'output/palu_smooth_visual_20261204T155407Z_3e0ae85c'
ARCHIVE=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
WIDTHS={'21120-Primary Road':8.0,'21121-Secondary Road':6.0,'21122-Local Road':4.0,'21124-Cart Track':2.0,'None':4.0}

def main():
 import sionna.rt as rt
 reg=inspect.getmodule(rt.ITURadioMaterial).ITU_MATERIALS_PROPERTIES
 if 'asphalt_concrete' not in reg:raise RuntimeError('asphalt_concrete absent from installed ITU registry')
 with zipfile.ZipFile(ARCHIVE) as z:found=[n for n in z.namelist() if n.endswith('_transportation_l.shp')]
 if len(found)!=1:raise ValueError('transportation layer ambiguous')
 roads=gpd.read_file('/vsizip/'+ARCHIVE.as_posix()+'/'+found[0]).to_crs(32750)
 if roads.crs.to_epsg()!=32750 or 'info' not in roads:raise ValueError('Unexpected CRS or schema')
 square=box(816600,9900600,818400,9902400);roads=roads[roads.intersects(square)].copy();unknown=set(roads['info'].fillna('None'))-set(WIDTHS)
 if unknown:raise ValueError('Unknown road class; no guessed width: '+str(unknown))
 mask=gpd.GeoSeries([translate(row.geometry.buffer(WIDTHS.get(row['info'] if row['info'] is not None else 'None')/2,cap_style='flat',join_style='round'),xoff=-817500,yoff=-9901500) for _,row in roads.iterrows()],crs=32750).union_all()
 ground=trimesh.load(BASE/'terrain.ply',force='mesh',process=False);verts=[];faces=[];zoffset=0.15
 for face in ground.faces:
  v=ground.vertices[face];triangle=Polygon(v[:,:2])
  if not triangle.intersects(mask):continue
  section=triangle.intersection(mask)
  if section.is_empty or section.area<=1e-10:continue
  for part in getattr(section,'geoms',[section]):
   if part.geom_type!='Polygon' or part.area<=1e-10:continue
   for tri in shapely.constrained_delaunay_triangles(part).geoms:
    if not part.covers(tri):continue
    coords=np.array(tri.exterior.coords[:3]);M=np.column_stack([v[:,0],v[:,1],np.ones(3)]);a,b,c=np.linalg.solve(M,v[:,2]);z=coords[:,0]*a+coords[:,1]*b+c+zoffset;start=len(verts);verts.extend([(float(q[0]),float(q[1]),float(w)) for q,w in zip(coords,z)]);faces.append((start,start+1,start+2))
 if not faces:raise ValueError('No road geometry intersects terrain')
 out=ROOT/'output'/('palu_smooth_roads_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 for p in BASE.iterdir():
  if p.is_file() and p.suffix.lower()=='.ply':shutil.copy2(p,out/p.name)
 mesh=trimesh.Trimesh(vertices=verts,faces=faces,process=False);mesh.export(out/'roads.ply')
 for variant in ['A','B0','B1','B2']:
  tree=ET.parse(BASE/(variant+'.xml'));root=tree.getroot();mat=ET.SubElement(root,'bsdf',type='itu-radio-material',id='material_roads_visual');ET.SubElement(mat,'string',name='type',value='asphalt_concrete');ET.SubElement(mat,'float',name='thickness',value='0.1');sh=ET.SubElement(root,'shape',type='ply',id='mesh-roads_visual');ET.SubElement(sh,'string',name='filename',value='roads.ply');ET.SubElement(sh,'boolean',name='face_normals',value='true');ET.SubElement(sh,'ref',id='material_roads_visual',name='bsdf');tree.write(out/(variant+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 data={'status':'experimental visual only; G2 FAIL, no radio coverage','source_dataset':str(ARCHIVE),'dataset_sha256':sha(ARCHIVE),'layer':found[0],'source_date':'EMSR317 07 PALU v3; road observation/attribute date not confirmed','method':'buffer transport centre lines by assumed half-width; intersect road polygons with land terrain triangles; interpolate elevations from each triangle and add 0.15m display offset','width_m_assumptions':WIDTHS,'line_counts':dict(collections.Counter(roads['info'].fillna('None'))),'line_count':len(roads),'roads_faces':len(faces),'roads_vertices':len(verts),'materials':'asphalt_concrete for every class including tracks; visualization assumption, road surface not verified','water':'no roads drawn over water/unknown holes or bridge reconstruction','osm_network_requests':0,'buildings_and_ground':'unchanged from smooth visual scene','files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}};(out/'provenance.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');print('OUTPUT',out);print('ROADS',len(roads),'COUNTS',data['line_counts'],'TRIANGLES',len(faces))
if __name__=='__main__':main()
