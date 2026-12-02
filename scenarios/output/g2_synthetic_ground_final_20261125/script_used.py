from pathlib import Path
import json,inspect,hashlib,importlib.metadata as md
import numpy as np,trimesh
import sionna.rt as rt,mitsuba as mi
R=Path(__file__).resolve().parents[1];O=R/'output/g2_synthetic_ground_final_20261125';O.mkdir(exist_ok=False);D=json.loads((R/'decisions.json').read_text(encoding='utf8'))
def dump(name,obj):
 with (O/name).open('x',encoding='utf8') as f:json.dump(obj,f,indent=2)
def mesh_scene(mode,delta,tag,empty=False):
 scene=rt.load_scene();scene.frequency=D['carrier_frequency_GHz']*1e9;scene.tx_array=rt.PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V');scene.rx_array=rt.PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V')
 if not empty:
  verts=[];faces=[]
  def quad(v):
   n=len(verts);verts.extend(v);faces.extend([[n,n+1,n+2],[n,n+2,n+3]])
  cuts=[-200,-10,10,200]
  for i in range(3):
   for j in range(3):
    x0,x1=cuts[i:i+2];y0,y1=cuts[j:j+2];z=0 if mode=='b' and i==j==1 else delta;quad([[x0,y0,z],[x1,y0,z],[x1,y1,z],[x0,y1,z]])
  if mode=='b' and delta:
   corners=[[-10,-10],[10,-10],[10,10],[-10,10]]
   for i in range(4):
    p,q=corners[i],corners[(i+1)%4];quad([[*p,0],[*q,0],[*q,delta],[*p,delta]])
  ground=trimesh.Trimesh(vertices=verts,faces=faces,process=False);gp=O/(tag+'_ground.ply');ground.export(gp)
  h=D['default_height_H0_m'];bp=O/(tag+'_building.ply');b=trimesh.creation.box(extents=[20,20,h]);b.apply_translation([0,0,h/2+(delta if mode=='a' else 0)]);b.export(bp)
  mat=rt.ITURadioMaterial(name='test_concrete',itu_type='concrete');scene.edit(add=[rt.SceneObject(fname=str(gp),name='ground',radio_material=mat),rt.SceneObject(fname=str(bp),name='block',radio_material=mat)])
 scene.add(rt.Transmitter(name='tx',position=[-60,0,D['tx_height_above_local_ground_m']+delta]));positions=[[40,0,32+delta],[-40,0,1.5+delta],[40,0,1.5+delta]]
 for i,p in enumerate(positions):scene.add(rt.Receiver(name='rx'+str(i),position=p))
 return scene,positions
solver=rt.PathSolver()
def solve(mode,delta,n,tag,empty=False):
 scene,pos=mesh_scene(mode,delta,tag,empty);paths=solver(scene,max_depth=3,samples_per_src=n,seed=42,los=True,specular_reflection=True,refraction=False,diffraction=False,diffuse_reflection=False);ar,ai=paths.a;ar,ai=np.array(ar),np.array(ai);valid=np.array(paths.valid);inter=np.array(paths.interactions);rows=[]
 for i,label in enumerate(['drone32','user_near','user_far']):
  coeff=ar[i,0,0,0]+1j*ai[i,0,0,0];v=valid[i].reshape(-1);ints=inter[:,i].reshape(inter.shape[0],-1);direct=np.all(ints==0,axis=0)&v;power=float(np.sum(np.abs(coeff[v])**2));distance=float(np.linalg.norm(np.array(pos[i])-np.array([-60,0,150+delta])));fspl=-20*np.log10(4*np.pi*distance*(D['carrier_frequency_GHz']*1e9)/299792458);los_power=float(np.sum(np.abs(coeff[direct])**2));rows.append({'mode':mode,'delta_m':delta,'receiver':label,'AGL_m':32 if i==0 else 1.5,'samples_per_src':n,'path_gain_db':10*np.log10(power) if power>0 else None,'LoS':bool(direct.any()),'paths':int(v.sum()),'direct_gain_db':10*np.log10(los_power) if los_power>0 else None,'FSPL_gain_db':float(fspl)})
 return rows
if __name__=='__main__':
 dump('api.json',{'backend':mi.variant(),'solver':str(inspect.signature(solver.__call__)),'load_scene':str(inspect.signature(rt.load_scene)),'versions':{k:md.version(k) for k in ['sionna-rt','mitsuba','drjit','numpy','trimesh']}})
 rows=[]
 for mode in ['a','b']:
  for delta in [-5,-3,-1,0,1,3,5]:
   tag=f'{mode}_{delta}';data=solve(mode,delta,100000,tag);dump(tag+'.json',data);rows+=data;print(tag,[(x['receiver'],x['path_gain_db'],x['LoS']) for x in data],flush=True)
 check=[]
 for mode in ['a','b']:
  check+=solve(mode,0,100000,mode+'_repeat');
  for delta in [-5,-3,-1,0,1,3,5]:check+=solve(mode,delta,200000,mode+'_double_'+str(delta))
 free=solve('free',0,100000,'free',True);dump('fspl.json',free);dump('checks_raw.json',check)
 for row in rows:
  baseline=next(x for x in rows if x['mode']==row['mode'] and x['receiver']==row['receiver'] and x['delta_m']==0);row['change_db']=row['path_gain_db']-baseline['path_gain_db'] if row['path_gain_db'] is not None and baseline['path_gain_db'] is not None else None
 dump('results.json',rows)
 comparisons=[]
 for c in check:
  x=next(v for v in rows if v['mode']==c['mode'] and v['delta_m']==c['delta_m'] and v['receiver']==c['receiver']);comparisons.append({'mode':c['mode'],'delta_m':c['delta_m'],'receiver':c['receiver'],'samples':c['samples_per_src'],'difference_db':c['path_gain_db']-x['path_gain_db'] if c['path_gain_db'] is not None and x['path_gain_db'] is not None else None,'los_same':x['LoS']==c['LoS']})
 dump('checks.json',{'fspl_error_db':[x['direct_gain_db']-x['FSPL_gain_db'] for x in free],'repeat_and_sample_comparisons':comparisons,'acceptance_threshold':None,'status':'DIAGNOSTIC ONLY; user threshold missing; no Palu validation'})
 dump('sha256.json',{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in O.iterdir() if p.is_file()})
