from pathlib import Path
import argparse,json,hashlib
import numpy as np,trimesh
from shapely.geometry import Polygon
R=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();o=args.output;o.mkdir(parents=True,exist_ok=False)
 def save(n,v):
  with (o/n).open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
 rows=[]
 for delta in [-5,-3,-1,0,1,3,5]:
  for size in [800,1600]:
   verts=[];faces=[];step_ids=[]
   def quad(v,step=False):
    n=len(verts);i=len(faces);verts.extend(v);faces.extend([[n,n+1,n+2],[n,n+2,n+3]])
    if step:step_ids.extend([i,i+1])
   # Exclude the building footprint from the central terrace to avoid a coincident bottom face.
   cuts=[-size/2,-12,-10,10,12,size/2]
   for i in range(5):
    for j in range(5):
     if i==j==2:continue
     x0,x1=cuts[i:i+2];y0,y1=cuts[j:j+2];inside=1<=i<=3 and 1<=j<=3;z=0 if inside else delta;quad([[x0,y0,z],[x1,y0,z],[x1,y1,z],[x0,y1,z]])
   if delta:
    corners=[[-12,-12],[12,-12],[12,12],[-12,12]]
    for i in range(4):
     a,b=corners[i],corners[(i+1)%4];quad([[*a,0],[*b,0],[*b,delta],[*a,delta]],True)
   ground=trimesh.Trimesh(vertices=verts,faces=faces,process=False);building=trimesh.creation.box(extents=[20,20,6]);building.apply_translation([0,0,3]);common=0
   # Coplanar positive-area overlap, not just identical triangles; tests all building faces.
   for tri in ground.triangles[step_ids]:
    normal=np.cross(tri[1]-tri[0],tri[2]-tri[0]);normal/=np.linalg.norm(normal);axis=int(np.argmax(abs(normal)));axes=[k for k in range(3) if k!=axis]
    for other in building.triangles:
     if np.max(abs((other-tri[0])@normal))<1e-8 and Polygon(tri[:,axes]).intersection(Polygon(other[:,axes])).area>1e-8:common+=1
   nondeg=bool(np.all(ground.area_faces>0));assert common==0 and nondeg and building.is_watertight
   tag=f'delta_{delta}_size_{size}';ground.export(o/(tag+'_ground.ply'));building.export(o/(tag+'_building.ply'));rows.append({'delta_m':delta,'side_m':size,'step_triangles':len(step_ids),'step_quads':len(step_ids)//2,'step_wall_coplanar_overlap_pairs':common,'nondegenerate_ground':nondeg,'building_watertight':bool(building.is_watertight),'step_wall_xy_clearance_m':2 if delta else None,'building_base_z_m':0,'rays':'NOT RUN: heights awaiting user','paths':'NOT RUN','interpretation':'не интерпретировать: RT and size-doubling response not tested'})
 save('geometry_checks.json',rows);save('assumptions.json',{'status':'PROPOSED SYNTHETIC GEOMETRY ONLY','step_offset_from_wall_m':2,'building_base_fixed_z_m':0,'central_terrace_z_m':0,'external_ground_z':'delta','why':'retain differential ground error under building, isolate step from walls; moving base with all outside ground would revert to common translation','mesh_tolerance_m':1e-8,'overlap_area_tolerance_m2':1e-8,'original_side_m':400,'prepared_sides_m':[800,1600],'no_radio_acceptance_threshold':None,'boundary_caveat':'finite exterior edges still exist. Enlargement alone does not prove removal of boundary artifacts. RT comparison awaits heights.'});save('pending_heights.json',{'drone_agl_m':{'proposal':32,'status':'ожидает ответа'},'tower_antenna_agl_m':{'proposal':32.5,'status':'ожидает ответа'},'user_rx_agl_m':{'proposal':1.5,'status':'ожидает ответа'},'vertical_order':'ожидает ответа: антенна на 0.5 м выше дрона или дрон выше антенны','future_links':['drone-user access','drone-tower backhaul'],'G2':'FAIL'})
 model=R.parent/'.venv/Lib/site-packages/sionna/rt/radio_materials/radio_material.py';save('provenance.json',{'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'diffraction_model_source':str(model),'diffraction_source_sha256':hashlib.sha256(model.read_bytes()).hexdigest(),'model':'RadioMaterial._diffraction_matrix: wedge-edge UTD Jones matrix, complex relative permittivity, wavenumber, distances and wedge geometry','no_RT_run':True})
 notes='''G2 FAIL. Geometry preparation only. Radio runs stopped pending height confirmation. No fallback decision.
Steps displaced outward 2m, square terrace 24x24m fixed z0; building20x20x6m fixed basez0. Full closed building, terrace excludes building bottom footprint, no coincident bottom surface. External ground delta; step8 triangles when delta!=0. Step-wall coplanar overlap count0 on both prepared sizes. Ground has finite outer boundary; 800/1600m RT response not checked. All delta outcomes НЕ ИНТЕРПРЕТИРОВАТЬ until ray checks and doubled-domain comparison.
Installed model RadioMaterial._diffraction_matrix uses UTD for wedge-edge diffraction, Jones matrix and complex material permittivity. Prior delta-1 roof path used diffraction; another had diffraction and reflection. This is model inclusion, not physical validation. Prior OFF run had no far-RX paths; this does not mean infinite attenuation. Old geometry paths are not new-geometry results.
Variant a only rigid translation control. No drone inference, no Palu transfer, no G3 or water mask. Current input heights not chosen. Incoherent/coherent comparison remains threshold not specified. FSPL checks free-space solver only; seed stability separate from correctness.
'''
 (o/'LIMITATIONS.txt').write_text(notes,encoding='utf8');save('sha256.json',{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in o.iterdir() if p.is_file()});print(json.dumps(rows,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
