"""Move preview tower to screenshot-estimated point; slider height 16..60m."""
from pathlib import Path
import sys
import numpy as np,trimesh,shapely
from shapely.geometry import Point
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from palu_visual_tower import add_tower_and_boundaries
SCENE=ROOT/'output/palu_filled_ground_20261204T171350Z_9bbc36b1'
# Approximate 2D projective mapping from screenshot using four C3 outline corners.
# User's yellow point (335,640 pixels). Guide outline is at z=30m, so this
# XY estimate ignores height/parallax and needs confirmation in interactive view.
XY_CORNERS=np.array([[-500,-500],[-500,500],[500,500],[500,-500]],dtype=float)
SCREEN_CORNERS=np.array([[423,139],[723,93],[950,186],[588,275]],dtype=float)
YELLOW=np.array([335.,640.,1.])

def selected_point():
 A=[];b=[]
 for (x,y),(u,v) in zip(XY_CORNERS,SCREEN_CORNERS):
  A.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
 H=np.append(np.linalg.solve(A,b),1.).reshape(3,3);q=np.linalg.inv(H)@YELLOW;x,y=(q[:2]/q[2]).tolist();point=Point(x,y)
 for name in ['terrain.ply','terrain_perimeter.ply','terrain_patches.ply']:
  m=trimesh.load(SCENE/name,force='mesh',process=False);polygons=shapely.polygons(m.vertices[m.faces,:2]);ids=np.flatnonzero(shapely.covers(polygons,point))
  if len(ids):
   t=m.vertices[m.faces[ids[0]]];c=np.linalg.solve(np.column_stack([t[:,:2],np.ones(3)]),t[:,2]);z=float(np.dot([x,y,1],c));return {'x_local_m':x,'y_local_m':y,'base_z_m':z,'x_utm_m':817500+x,'y_utm_m':9901500+y,'terrain_mesh':name,'status':'approximate position inferred from image; parallax not corrected'}
 raise ValueError('Approximate image point falls outside available terrain')

def create_selected_tower(scene,height=30):
 tower,outlines,previous=add_tower_and_boundaries(scene);target=selected_point();attr=tower.geometry.attributes['position'];base=np.asarray(attr.array,dtype=np.float32).copy();count=len(scene.objects)
 def set_height(value):
  value=float(value)
  if not 16<=value<=60:raise ValueError('Tower height must be between 16m and 60m')
  v=base.copy();v[:,0]+=target['x_local_m']-previous['x_local_m'];v[:,1]+=target['y_local_m']-previous['y_local_m'];v[:,2]=target['base_z_m']+np.clip(v[:,2]-previous['base_z_m'],0,previous['height_m'])*(value/previous['height_m']);attr.array=v;attr.needsUpdate=True
  if len(scene.objects)!=count:raise RuntimeError('Radio scene unexpectedly changed')
 set_height(height);target.update({'height_m':float(height),'height_range_m':[16,60],'reference_height_m':30,'height_default_status':'assumed midpoint-ish adjustable choice, not measurement','original_height_m':previous['height_m']})
 return tower,outlines,target,set_height
