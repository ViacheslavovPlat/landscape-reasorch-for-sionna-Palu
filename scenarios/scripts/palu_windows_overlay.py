"""Illustrative windows added only to preview; not part of radio scene."""
from pathlib import Path
import numpy as np
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshBasicMaterial
ROOT=Path(__file__).resolve().parents[1]
WINDOWS=ROOT/'output/palu_soft_bank_windows_20261204T162016Z_e5feaded'
def add_windows(scene,variant):
 viewer=getattr(scene,'_preview_widget',None)
 if viewer is None or not hasattr(viewer,'_p3s_scene'):raise RuntimeError('Unsupported installed preview widget')
 if variant not in ('A','B0','B1','B2'):raise ValueError('Unknown variant')
 points=np.load(WINDOWS/('windows_A.npy' if variant=='A' else 'windows_B.npy'),allow_pickle=False)
 if points.ndim!=2 or points.shape[1]!=3 or not np.isfinite(points).all():raise ValueError('Invalid windows geometry')
 mesh=Mesh(geometry=BufferGeometry(attributes={'position':BufferAttribute(array=points,normalized=False)}),material=MeshBasicMaterial(color='#65bee6',side='DoubleSide'),name='visual_only_illustrative_windows');before=len(scene.objects);viewer._p3s_scene.children=tuple(viewer._p3s_scene.children)+(mesh,)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly modified')
 return mesh,len(points)//6
