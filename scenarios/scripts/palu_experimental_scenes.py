"""Experimental Palu visual scenes; never use for propagation without approval."""
from pathlib import Path
from datetime import datetime,timezone
import sys,uuid,json,hashlib,inspect,zipfile,collections
import numpy as np, geopandas as gpd,rasterio,trimesh
from pyproj import Transformer
from shapely.geometry import box
from shapely.affinity import translate
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
from build_scene import resolve_height,polygon_parts,extrude_polygon

def run(output=None):
 import sionna.rt as rt
 reg=inspect.getmodule(rt.ITURadioMaterial).ITU_MATERIALS_PROPERTIES
 for name in ['concrete','very_dry_ground','brick']:
  if name not in reg:raise RuntimeError('ITU material unavailable: '+name)
 out=Path(output) if output else ROOT/'output'/('palu_experimental_scenes_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 paths={'buildings':ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','terrain':ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif','mask':ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif','damage':ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'}
 region=box(816600,9900600,818400,9902400);center=(817500,9901500);g=read_features(paths['buildings'],'2018-09-27T23:59:59Z');g=g[g.intersects(region)].reset_index(drop=True)
 with zipfile.ZipFile(paths['damage']) as z: layers=[n for n in z.namelist() if n.endswith('_built_up_p.shp')]
 if len(layers)!=1:raise ValueError('built_up_p layer ambiguous')
 damage=gpd.read_file('/vsizip/'+paths['damage'].as_posix()+'/'+layers[0]).to_crs(32750);damage=damage[damage.geometry.intersects(region)];sidx=g.sindex;labels=collections.defaultdict(list);point_stats=collections.Counter()
 for p in damage.itertuples():
  ids=sidx.query(p.geometry,predicate='intersects')
  if len(ids)==0:point_stats['no_building']+=1
  elif len(ids)>1:point_stats['multiple_buildings']+=1
  else:labels[int(ids[0])].append(str(p.damage_gra));point_stats['one_building']+=1
 status={};
 for i,ls in labels.items():
  if len(ls)==1:status[i]=ls[0]
  else:status[i]='ambiguous_multiple_assessments'
 togeo=Transformer.from_crs(32750,4326,always_xy=True);toutm=Transformer.from_crs(4326,32750,always_xy=True)
 cfg={'level_height_m':3.,'default_height_m':6.,'minimum_footprint_area_m2':0.,'minimum_triangle_area_m2':0.,'geometry_area_relative_tolerance':1e-5};candidates={k:[] for k in ['A','B0','B1','B2']};rubble_meshes={'B1':[],'B2':[]};counts=collections.Counter();errors=[];height_fallback_destroyed=0;h_values=[]
 with rasterio.open(paths['terrain']) as ds,rasterio.open(paths['mask']) as wm:
  if ds.transform!=wm.transform or ds.shape!=wm.shape:raise ValueError('terrain and mask grid mismatch')
  h=ds.read(1,masked=True).astype(float).filled(np.nan)*ds.scales[0]+ds.offsets[0];mask=wm.read(1,masked=True)
  for i,row in g.iterrows():
   point=row.geometry.intersection(region).representative_point();sample=next(ds.sample([togeo.transform(point.x,point.y)],masked=True))[0]
   if np.ma.is_masked(sample):errors.append({'id':str(row.id),'reason':'missing_terrain'});continue
   base=float(sample)*ds.scales[0]+ds.offsets[0];height,source=resolve_height(row,cfg);damage_class=status.get(i,'status_unset');counts['height_'+source]+=1;counts['class_'+damage_class]+=1
   try:
    parts=[extrude_polygon(translate(p,xoff=-center[0],yoff=-center[1]),height,cfg) for p in polygon_parts(row.geometry)]
    if not parts:raise ValueError('no polygon geometry')
    mesh=trimesh.util.concatenate(parts);mesh.apply_translation([0,0,base]);candidates['A'].append(mesh)
    if damage_class=='Destroyed':
     counts['destroyed_accepted']+=1;height_fallback_destroyed+=source=='assumed_default'
     for variant,k in [('B1',.33),('B2',.66)]:
      rubble=max(.5,min(3.,k*height));other=mesh.copy();other.vertices[:,2]=base+(other.vertices[:,2]-base)*rubble/height;rubble_meshes[variant].append(other)
      if variant=='B1':h_values.append(rubble)
    else:
     for variant in ['B0','B1','B2']:candidates[variant].append(mesh)
   except ValueError as exc:errors.append({'id':str(row.id),'reason':str(exc)})
  rows,cols=np.where((~np.ma.getmaskarray(mask))&(mask.data==0)&np.isfinite(h));vertices=[];faces=[]
  for row,col in zip(rows,cols):
   corners=[ds.transform*(col,row),ds.transform*(col+1,row),ds.transform*(col+1,row+1),ds.transform*(col,row+1)];x,y=toutm.transform(*zip(*corners));x=np.asarray(x)-center[0];y=np.asarray(y)-center[1]
   if not region.covers(__import__('shapely').geometry.Point(float(x.mean()+center[0]),float(y.mean()+center[1]))):continue
   idx=len(vertices);vertices.extend([(float(xx),float(yy),float(h[row,col])) for xx,yy in zip(x,y)]);faces.extend([(idx,idx+2,idx+1),(idx,idx+3,idx+2)])
  terrain=trimesh.Trimesh(vertices=vertices,faces=faces,process=False);terrain.export(out/'terrain.ply');counts['terrain_land_cells']=len(faces)//2
 for variant,items in candidates.items():
  if not items:raise ValueError('empty buildings '+variant)
  trimesh.util.concatenate(items).export(out/(variant+'_buildings.ply'))
  if variant in rubble_meshes and rubble_meshes[variant]:trimesh.util.concatenate(rubble_meshes[variant]).export(out/(variant+'_rubble.ply'))
  root=ET.Element('scene',version='2.1.0')
  for ident,itu in [('buildings','concrete'),('ground','very_dry_ground'),('rubble','brick')]:
   m=ET.SubElement(root,'bsdf',type='itu-radio-material',id='material_'+ident);ET.SubElement(m,'string',name='type',value=itu);ET.SubElement(m,'float',name='thickness',value='0.1')
  for ident,file,ref in [('mesh-buildings',variant+'_buildings.ply','buildings'),('mesh-ground','terrain.ply','ground')]:
   sh=ET.SubElement(root,'shape',type='ply',id=ident);ET.SubElement(sh,'string',name='filename',value=file);ET.SubElement(sh,'boolean',name='face_normals',value='true');ET.SubElement(sh,'ref',id='material_'+ref,name='bsdf')
  if variant in rubble_meshes and rubble_meshes[variant]:
   sh=ET.SubElement(root,'shape',type='ply',id='mesh-rubble');ET.SubElement(sh,'string',name='filename',value=variant+'_rubble.ply');ET.SubElement(sh,'boolean',name='face_normals',value='true');ET.SubElement(sh,'ref',id='material_rubble',name='bsdf')
  ET.ElementTree(root).write(out/(variant+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 report={'status':'experimental visual scene; G2 FAIL; DO NOT USE FOR RADIO COVERAGE','created_utc':datetime.now(timezone.utc).isoformat(),'sources':{k:{'path':str(p),'sha256':sha(p)} for k,p in paths.items()},'input_buildings':len(g),'accepted_buildings_A':len(candidates['A']),'objects_B0':len(candidates['B0']),'objects_B1':len(candidates['B1'])+len(rubble_meshes['B1']),'objects_B2':len(candidates['B2'])+len(rubble_meshes['B2']),'counts':dict(counts),'point_matching':dict(point_stats),'damaged_point_rule':'point intersects exactly one full G1 building; building has exactly one assessment; otherwise unresolved','height_default_destroyed_count':int(height_fallback_destroyed),'B1_height_m':{'n':len(h_values),'min':min(h_values) if h_values else None,'median':float(np.median(h_values)) if h_values else None,'max':max(h_values) if h_values else None},'discarded':errors,'assumptions':{'terrain':'GEDTM v1.1 unvalidated; per pixel flat quad, no smoothing; gaps and discontinuities','land_mask':'coastline side OR GEDTM water, unvalidated; applied ONLY to visualization; do not use for coverage','water_surface':'none; water areas are holes','building_footprints':'full G1 objects intersecting 1800m scene; no crop','building_base':'nearest GEDTM at representative point','height_default_m':6,'level_height_m':3,'B0':'destroyed buildings removed','B1':'height clamp(0.33*h,0.5,3.0) m','B2':'height clamp(0.66*h,0.5,3.0) m','B_material':'brick for rubble, visual distinction only, unverified; separate ITU material, not measured','materials':'ITU concrete and very_dry_ground, unverified; 0.1m thickness assumed; NOT for radio','center_utm_50s_m':[817500,9901500]},'files_sha256':{p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');return out,report
if __name__=='__main__':
 p,r=run();print('OUTPUT',p);print(json.dumps({k:v for k,v in r.items() if k not in ('sources','discarded','files_sha256')},ensure_ascii=False,indent=2))
