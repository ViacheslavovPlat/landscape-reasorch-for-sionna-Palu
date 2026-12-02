"""Build buildings-only, nonvalidated Sionna RT scene for interactive preview."""
from pathlib import Path
import sys,json,hashlib,uuid,inspect
from datetime import datetime,timezone
import numpy as np,trimesh,rasterio
from shapely.geometry import box
from shapely.affinity import translate
from pyproj import Transformer
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
from build_scene import resolve_height,polygon_parts,extrude_polygon

def create_preview():
 import sionna.rt as rt
 props=getattr(inspect.getmodule(rt.ITURadioMaterial),'ITU_MATERIALS_PROPERTIES')
 if 'concrete' not in props:raise RuntimeError('concrete is not in this installed Sionna ITU material registry')
 src=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet';dem=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif'
 out=ROOT/'output'/('palu_sionna_preview_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 buildings=read_features(src,'2018-09-27T23:59:59Z');area=box(817000,9901000,818000,9902000);buildings=buildings[buildings.intersects(area)];converter=Transformer.from_crs(32750,4326,always_xy=True)
 cfg={'level_height_m':3.,'default_height_m':6.,'minimum_footprint_area_m2':0.,'minimum_triangle_area_m2':0.,'geometry_area_relative_tolerance':1e-5};meshes=[];errors=[];sources={}
 with rasterio.open(dem) as ds:
  for _,row in buildings.iterrows():
   ident=str(row['id']);center=row.geometry.intersection(area).representative_point();sample=next(ds.sample([converter.transform(center.x,center.y)],masked=True))[0]
   if np.ma.is_masked(sample):errors.append({'id':ident,'reason':'terrain_nodata'});continue
   base=float(sample)*ds.scales[0]+ds.offsets[0];height,source=resolve_height(row,cfg)
   try:
    parts=[extrude_polygon(translate(poly,xoff=-817500,yoff=-9901500),height,cfg) for poly in polygon_parts(row.geometry)]
    if not parts:raise ValueError('no polygon parts')
    mesh=trimesh.util.concatenate(parts);mesh.apply_translation([0,0,base]);meshes.append(mesh);sources[source]=sources.get(source,0)+1
   except ValueError as exc:errors.append({'id':ident,'reason':str(exc)})
 if not meshes:raise RuntimeError('No valid buildings; scene not created')
 merged=trimesh.util.concatenate(meshes);merged.export(out/'buildings.ply',file_type='ply')
 root=ET.Element('scene',version='2.1.0');mat=ET.SubElement(root,'bsdf',type='itu-radio-material',id='preview_material');ET.SubElement(mat,'string',name='type',value='concrete');ET.SubElement(mat,'float',name='thickness',value='0.1');shape=ET.SubElement(root,'shape',type='ply',id='mesh-preview_buildings');ET.SubElement(shape,'string',name='filename',value='buildings.ply');ET.SubElement(shape,'boolean',name='face_normals',value='true');ET.SubElement(shape,'ref',id='preview_material',name='bsdf');ET.ElementTree(root).write(out/'scene.xml',encoding='utf-8',xml_declaration=True)
 scene=rt.load_scene(str(out/'scene.xml'),merge_shapes=False)
 sha=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
 data={'status':'experimental visualization only; G2 FAIL; not accepted for propagation','created_utc':datetime.now(timezone.utc).isoformat(),'source_osm':str(src),'source_osm_sha256':sha(src),'source_terrain':str(dem),'source_terrain_sha256':sha(dem),'building_objects_before_merge':len(meshes),'missing_or_filtered':errors,'input_count':len(buildings),'height_sources':sources,'assumptions':{'height_default_m':6,'level_height_m':3,'base':'GEDTM at representative point of intersection with C3','material':'ITU concrete, unverified for Palu','material_thickness_m':0.1,'terrain_mesh':'none','water_surface':'none','footprints':'full G1 objects intersecting C3, not cropped','local_origin_UTM50S_m':[817500,9901500]},'files':{'buildings.ply':sha(out/'buildings.ply'),'scene.xml':sha(out/'scene.xml')},'sionna_objects':len(scene.objects),'versions':'see environment; no packages installed'}
 (out/'provenance.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');return scene,out,data
