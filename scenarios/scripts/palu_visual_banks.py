"""Visual-only banks descending from GEDTM to assumed water level."""
from pathlib import Path
import uuid,shutil,json,hashlib
from datetime import datetime,timezone
import geopandas as gpd,numpy as np,shapely,trimesh
from shapely.affinity import translate
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'output/palu_smooth_coast_20261204T160812Z_0a1910ab'
def build():
 out=ROOT/'output'/('palu_sky_coast_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 for p in BASE.iterdir():
  if p.is_file() and p.suffix.lower() in ['.xml','.ply']:shutil.copy2(p,out/p.name)
 geo=gpd.read_file(BASE/'coast_comparison.geojson').to_crs(32750);water=geo[geo.kind.isin(['coast_smoothed','gedtm_internal_water'])].geometry.union_all();water=translate(water,xoff=-817500,yoff=-9901500)
 ground=trimesh.load(BASE/'terrain.ply',force='mesh',process=False);unique,counts=np.unique(np.sort(ground.edges,axis=1),axis=0,return_counts=True);edges=unique[counts==1];v=ground.vertices[edges];d0=shapely.distance(shapely.points(v[:,0,0],v[:,0,1]),water.boundary);d1=shapely.distance(shapely.points(v[:,1,0],v[:,1,1]),water.boundary);selected=v[(d0<0.1)&(d1<0.1)]
 vertices=[];faces=[]
 for edge in selected:
  a,b=edge;a0=(a[0],a[1],0.0);b0=(b[0],b[1],0.0);i=len(vertices);vertices.extend([a,b,a0,b0]);faces.extend([(i,i+2,i+1),(i+1,i+2,i+3)])
 banks=trimesh.Trimesh(vertices=vertices,faces=faces,process=False);banks.vertices=np.asarray(banks.vertices,dtype=np.float32).astype(np.float64);drop=int(np.sum(banks.area_faces<=1e-10));banks.update_faces(banks.area_faces>1e-10);banks.remove_unreferenced_vertices()
 if len(banks.faces)==0:raise ValueError('No valid bank faces')
 banks.export(out/'shore_banks.ply')
 for v in ['A','B0','B1','B2']:
  tree=ET.parse(BASE/(v+'.xml'));root=tree.getroot();sh=ET.SubElement(root,'shape',type='ply',id='mesh-shore_banks');ET.SubElement(sh,'string',name='filename',value='shore_banks.ply');ET.SubElement(sh,'boolean',name='face_normals',value='true');ET.SubElement(sh,'ref',id='material_ground',name='bsdf');tree.write(out/(v+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 data={'status':'experimental visual only; G2 FAIL; not for radio','base_scene':str(BASE),'method':'find terrain mesh boundary edges with both endpoints within 0.1m of water hypothesis polygon; add vertical face from each edge to z=0','water_level_z_m_assumption':0,'bank_shape':'vertical wall, visualization only, not bathymetry or observed shore','selected_coast_edges':len(selected),'bank_triangles':len(banks.faces),'degenerate_triangles_removed':drop,'limitations':['shoreline and z=0 not verified','shore bank is not a measured underwater slope','rough water or tidal variations not modeled','may be gaps not associated with matched shore edges','buildings, roads and synthetic trees may overlap water'],'files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');print('OUTPUT',out,'EDGES',len(selected),'BANK_FACES',len(banks.faces),'REMOVED',drop)
if __name__=='__main__':build()
