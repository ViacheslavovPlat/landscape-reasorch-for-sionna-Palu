from pathlib import Path
import argparse,json,hashlib,inspect
import numpy as np,trimesh
import sionna.rt as rt,mitsuba as mi
from sionna.rt.constants import InteractionType
R=Path(__file__).resolve().parents[1];SRC=R/'output/g2_shadow_test_final_20261125'
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();O=args.output;O.mkdir(parents=True,exist_ok=False)
 def save(n,obj):
  with (O/n).open('x',encoding='utf8') as f:json.dump(obj,f,ensure_ascii=False,indent=2)
 save('api.json',{'solver':str(inspect.signature(rt.PathSolver.__call__)),'codes':{k:getattr(InteractionType,k) for k in ['NONE','SPECULAR','DIFFRACTION']},'ray_intersect_doc':inspect.getdoc(mi.Scene.ray_intersect),'paths_tau_doc':inspect.getdoc(rt.Paths.tau),'backend':mi.variant()})
 summary=[];inputs={}
 for delta in [-5,-3,-1,0,1,3,5]:
  scene=rt.load_scene();scene.frequency=3.5e9;scene.tx_array=rt.PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V');scene.rx_array=rt.PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V');mat=rt.ITURadioMaterial(name='concrete_test',itu_type='concrete');objects=[]
  for kind in ['ground','building']:
   f=SRC/f'b_{delta}_11_3.5e+09_{kind}.ply';assert f.exists(),f;inputs[str(f)]=hashlib.sha256(f.read_bytes()).hexdigest();objects.append(rt.SceneObject(name=kind,fname=str(f),radio_material=mat))
  scene.edit(add=objects);tx=[-30,0,9+delta];positions=[[40,0,1.5+delta],[-40,0,1.5+delta]];scene.add(rt.Transmitter(name='tx',position=tx))
  for i,pp in enumerate(positions):scene.add(rt.Receiver(name=f'rx{i}',position=pp))
  probes=[]
  if delta:
   for label,origin,direction in [('west',[-11,0,delta/2],[1,0,0]),('east',[11,0,delta/2],[-1,0,0]),('south',[0,-11,delta/2],[0,1,0]),('north',[0,11,delta/2],[0,-1,0])]:
    ray=mi.Ray3f(mi.Point3f(origin),mi.Vector3f(direction));ray.maxt=2;hit=scene.mi_scene.ray_intersect(ray);valid=bool(np.array(hit.is_valid()).reshape(-1)[0]);probes.append({'side':label,'origin':origin,'hit':valid,'distance_m':float(np.array(hit.t).reshape(-1)[0]) if valid else None,'primitive':int(np.array(hit.prim_index).reshape(-1)[0]) if valid else None,'shape':str(hit.shape),'position':np.array(hit.p).reshape(-1).tolist() if valid else None})
  save(f'steps_{delta}.json',probes)
  entry={'delta_m':delta,'step_hits':sum(x['hit'] for x in probes),'step_probes':len(probes),'interpretation':'do not interpret attenuation; geometry/diffraction diagnostic'}
  for enabled in [False,True]:
   paths=rt.PathSolver()(scene,max_depth=3,samples_per_src=100000,seed=11,los=True,specular_reflection=True,refraction=False,diffuse_reflection=False,diffraction=enabled,edge_diffraction=enabled);ar,ai=map(np.array,paths.a);valid=np.array(paths.valid);ints=np.array(paths.interactions);tau=np.array(paths.tau);verts=np.array(paths.vertices);objs=np.array(paths.objects);cir,_=paths.cir(normalize_delays=False,out_type='numpy');bb=cir[0]+1j*cir[1] if isinstance(cir,tuple) else np.asarray(cir);allpaths=[];rec=[]
   for i,name in enumerate(['far','near']):
    vv=valid[i].reshape(-1);inter=ints[:,i].reshape(ints.shape[0],-1);vt=verts[:,i].reshape(verts.shape[0],-1,3);ob=objs[:,i].reshape(objs.shape[0],-1);a=(ar[i]+1j*ai[i]).reshape(-1);t=tau[i].reshape(-1);co=bb[i].reshape(-1)
    for k in np.where(vv)[0]:
     types=inter[:,k];points=[vt[j,k].tolist() for j in range(len(types)) if types[j]!=0];poly=np.array([tx]+points+[positions[i]]);length=float(np.linalg.norm(np.diff(poly,axis=0),axis=1).sum());power=float(abs(complex(a[k]))**2);allpaths.append({'receiver':name,'path_index':int(k),'delay_s':float(t[k]),'length_from_delay_m':float(t[k]*299792458),'polyline_length_m':length,'reflections':int(np.sum(types==InteractionType.SPECULAR)),'diffractions':int(np.sum(types==InteractionType.DIFFRACTION)),'interaction_codes':types.tolist(),'object_ids':ob[:,k].tolist(),'interaction_vertices_m':points,'path_gain_db':10*np.log10(power) if power else None})
    power=float(np.sum(abs(a[vv].astype(np.complex128))**2));cp=float(abs(np.sum(co[vv].astype(np.complex128)))**2);rec.append({'receiver':name,'paths':int(vv.sum()),'LoS':bool(np.any(vv & np.all(inter==0,axis=0))),'gain_db':10*np.log10(power) if power else None,'coherent_db':10*np.log10(cp) if cp else None,'reflection_paths':sum(x['reflections']>0 for x in allpaths if x['receiver']==name),'diffraction_paths':sum(x['diffractions']>0 for x in allpaths if x['receiver']==name)})
   save(f'paths_{delta}_diffraction_{enabled}.json',allpaths);entry['diffraction_on' if enabled else 'diffraction_off']=rec
  summary.append(entry);print(json.dumps(entry),flush=True)
 save('summary.json',{'G2':'FAIL','threshold':None,'configuration':'current synthetic TX9m, RX1.5m, block6m; no drones; mode b','rows':summary});save('provenance.json',{'input_sha256':inputs,'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'no_overwrite':'mkdir exist_ok=False; exclusive JSON writes','seed':11,'samples_per_src':100000})
 save('sha256.json',{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in O.iterdir() if p.is_file()})
if __name__=='__main__':main()
