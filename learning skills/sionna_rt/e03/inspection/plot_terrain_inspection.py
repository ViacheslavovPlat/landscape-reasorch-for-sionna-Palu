"""Diagnostic view only: invalid triangles omitted, source mesh not repaired."""
from pathlib import Path
import json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize
from matplotlib.collections import PolyCollection
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

folder = Path(__file__).resolve().parent
data = np.load(folder / 'terrain_base_geometry.npz')
v, t = data['vertices'], data['triangles']
finite = np.isfinite(v).all(axis=1)
good = finite[t].all(axis=1)
faces = v[t[good]]
z = faces[:, :, 2].mean(axis=1)
norm = Normalize(z.min(), z.max())
colors = plt.get_cmap('terrain')(norm(z))
fig = plt.figure(figsize=(13, 6), layout='constrained')
ax = fig.add_subplot(121, projection='3d')
ax.add_collection3d(Poly3DCollection(faces, facecolors=colors, edgecolors='none', rasterized=True))
lo, hi = v[finite].min(axis=0), v[finite].max(axis=0)
ax.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2]), xlabel='X', ylabel='Y', zlabel='Z', title='Форма исходной сетки')
ax.set_box_aspect(hi-lo)
ax.view_init(elev=33, azim=-60)
top = fig.add_subplot(122)
top.add_collection(PolyCollection(faces[:, :, :2], facecolors=colors, edgecolors='none', rasterized=True))
top.set(xlim=(lo[0],hi[0]), ylim=(lo[1],hi[1]), xlabel='X', ylabel='Y', title='Вид сверху; цвет — высота Z')
top.set_aspect('equal')
fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap='terrain'), ax=top, shrink=.8, label='Z, единицы Blender')
fig.suptitle(f'Диагностика рельефа: масштаб в метрах ещё не выбран\n{int((~good).sum())} треугольников с некорректными координатами исключены ТОЛЬКО из изображения', fontsize=12)
fig.savefig(folder / 'terrain_inspection.png', dpi=150)
report={'invalid_vertices':int((~finite).sum()), 'triangles_with_invalid_vertices':int((~good).sum()), 'displayed_triangles':int(good.sum()), 'source_repaired':False}
(folder / 'plot_inspection.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
