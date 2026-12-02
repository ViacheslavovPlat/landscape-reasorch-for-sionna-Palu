from pathlib import Path
import ast,json,inspect,hashlib,importlib.metadata as md
import numpy as np,trimesh,sionna.rt as rt,mitsuba as mi
R=Path(__file__).resolve().parents[1];O=R/'output/g2_shadow_test_final_20261125';O.mkdir(exist_ok=False);D={'carrier_frequency_GHz':3.5,'default_height_H0_m':6,'tx_height_above_local_ground_m':9}
# Reuse the previously tested geometry builder without executing its module-level run.
src=(R/'scripts/g2_synthetic_ground.py').read_text(encoding='utf8');tree=ast.parse(src);node=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='mesh_scene');code=ast.unparse(node).replace('[-60, 0,','[-30, 0,').replace('positions = [[40, 0, 32 + delta], [-40, 0, 1.5 + delta], [40, 0, 1.5 + delta]]','positions = [[40, 0, 1.5 + delta], [-40, 0, 1.5 + delta]]');assert '32 + delta' not in code;exec(code)
def save(n,x):
 with (O/n).open('x',encoding='utf8') as f:json.dump(x,f,indent=2)
def db(p):return float(10*np.log10(p)) if p>0 else None
solver=rt.PathSolver()
def run(mode,delta,seed,free=False,freq=3.5e9):
 tag=f'{mode}_{delta}_{seed}_{freq:g}';scene,pos=mesh_scene(mode,delta,tag,free);scene.frequency=freq;paths=solver(scene,max_depth=3,samples_per_src=100000,seed=seed,los=True,specular_reflection=True,refraction=False,diffraction=not free,edge_diffraction=not free,diffuse_reflection=False);ar,ai=map(np.array,paths.a);v=np.array(paths.valid);it=np.array(paths.interactions);cir,tau=paths.cir(normalize_delays=False,out_type='numpy');bb=cir[0]+1j*cir[1] if isinstance(cir,tuple) else np.asarray(cir);rows=[]
 for i,label in enumerate(['far','near']):
  a=(ar[i]+1j*ai[i]).reshape(-1);valid=v[i].reshape(-1);ints=it[:,i].reshape(it.shape[0],-1);direct=np.all(ints==0,axis=0)&valid;c=bb[i].reshape(-1);gain=db(np.sum(abs(a[valid].astype(np.complex128))**2));coh=db(abs(np.sum(c[valid].astype(np.complex128)))**2);dist=np.linalg.norm(np.array(pos[i])-np.array([-30,0,9+delta]));fspl=-20*np.log10(4*np.pi*dist*freq/299792458);row={'mode':mode,'delta_m':delta,'seed':seed,'receiver':label,'frequency_hz':freq,'gain_db':gain,'coherent_gain_db':coh,'coherent_minus_incoherent_db':None if gain is None or coh is None else coh-gain,'LoS':bool(direct.any()),'path_count':int(valid.sum()),'direct_gain_db':db(np.sum(abs(a[direct].astype(np.complex128))**2)),'FSPL_gain_db':float(fspl),'interaction_codes':sorted(set(map(int,ints[:,valid].ravel())))};rows.append(row)
 save(tag+'.json',rows);print(tag,[(x['receiver'],x['gain_db'],x['LoS'],x['path_count']) for x in rows],flush=True);return rows
if __name__=='__main__':
 save('api.json',{'solver':str(inspect.signature(rt.PathSolver.__call__)),'cir':str(inspect.signature(rt.Paths.cir)),'cir_documentation':inspect.getdoc(rt.Paths.cir),'backend':mi.variant(),'versions':{x:md.version(x) for x in ['sionna-rt','mitsuba','drjit']}});rows=[]
 for mode in ['a','b']:
  for d in [-5,-3,-1,0,1,3,5]:rows+=run(mode,d,11)
 seeds=[]
 for mode in ['a','b']:
  for d in [0,3]:
   for seed in [22,33,44,55]:seeds+=run(mode,d,seed)
 free=run('free',0,11,True,2.4e9)+run('free',0,11,True,3.5e9)
 save('results.json',rows);save('seeds.json',seeds);save('fspl.json',free)
