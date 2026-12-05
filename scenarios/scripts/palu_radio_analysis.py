"""Ray tracing of the Palu relay chain and terrain-following RSS from its last TX.

Usage (after building a chain):
    result = analyze_network(chain, area_size_m=300, cell_size_m=5)

Requires the Sionna RT PathSolver and mesh RadioMapSolver APIs. Radio hops
are evaluated individually. The coverage map assumes an active final drone;
it is NOT an end-to-end availability, throughput, interference, or SINR map.
Only scene.objects participate in radio propagation; preview-only overlays do not.
"""

from contextlib import contextmanager
from importlib.metadata import version, PackageNotFoundError
import inspect
import json

import numpy as np
from palu_drone_chain import xyz


def as_numpy(value):
    return np.asarray(value.numpy() if hasattr(value, "numpy") else value)


def scalar(value):
    values = as_numpy(value).reshape(-1)
    if values.size != 1 or not np.isfinite(values[0]):
        raise ValueError("Очікується скінченне скалярне значення.")
    return float(values[0])


def watts_to_dbm(power):
    power = np.asarray(power, dtype=float)
    if not np.isfinite(power).all() or np.any(power < 0):
        raise ValueError("Отримано некоректну потужність: NaN, infinity або від’ємне значення.")
    result = np.full(power.shape, -np.inf)
    np.log10(power, out=result, where=power > 0)
    return 10 * result + 30


def rss_from_gain(path_gain, power_dbm):
    gain = np.asarray(path_gain, dtype=float)
    return watts_to_dbm(gain * 10 ** ((float(power_dbm) - 30) / 10))


@contextmanager
def active_devices(scene, selected):
    """Temporarily isolate a hop; restore original objects AND order on failure."""
    original = list(scene.transmitters.values()) + list(scene.receivers.values())
    for device in selected:
        if scene.get(device.name) is not device:
            raise ValueError(f"Пристрій {device.name} більше не належить цій сцені.")
    try:
        for device in original:
            scene.remove(device.name)
        for device in selected:
            scene.add(device)
        yield
    finally:
        for name in list(scene.transmitters) + list(scene.receivers):
            scene.remove(name)
        for device in original:
            scene.add(device)


def solver_kwargs(solver, requested):
    params = inspect.signature(solver.__call__).parameters
    result = {}
    for key, value in requested.items():
        if key in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            result[key] = value
        elif key in ("diffraction", "edge_diffraction") and value is False:
            continue
        else:
            raise RuntimeError(f"Встановлена версія Sionna RT не підтримує параметр {key}. "
                               "Надішли версію sionna-rt та цей текст помилки.")
    return result


def paths_summary(paths, tx_position, rx_position, power_dbm, max_paths_drawn=50):
    """Noncoherent SISO RSS; geometry from real traced interactions, not straight substitutes."""
    valid = as_numpy(paths.valid).astype(bool).reshape(-1)
    p = valid.size
    a, _ = paths.cir(normalize_delays=False, out_type="numpy")
    a = np.asarray(a)
    # Exactly one TX, RX, antenna at each end, and one time step are required.
    if a.size != p:
        raise ValueError(f"Очікується SISO CIR з {p} коефіцієнтами; отримано {a.shape}.")
    coefficients = a.reshape(-1)
    if not np.isfinite(coefficients[valid]).all():
        raise ValueError("PathSolver повернув нескінченні коефіцієнти або NaN.")
    gains = np.where(valid, np.abs(coefficients) ** 2, 0.0)
    vertices = as_numpy(paths.vertices)
    depth = vertices.shape[0]
    if depth:
        vertices = vertices.reshape(depth, p, 3)
        interactions = as_numpy(paths.interactions).reshape(depth, p)
    else:
        vertices = np.empty((0, p, 3))
        interactions = np.empty((0, p), dtype=np.uint32)
    los = bool(np.any(valid & np.all(interactions == 0, axis=0)))
    selected = np.flatnonzero(valid)
    selected = selected[np.argsort(gains[selected])[::-1]][:max_paths_drawn]
    segments = []
    for k in selected:
        points = np.vstack([xyz(tx_position), vertices[interactions[:, k] != 0, k], xyz(rx_position)])
        if not np.isfinite(points).all():
            raise ValueError("Некоректні координати знайденого променя.")
        segments.extend(zip(points[:-1], points[1:]))
    return {
        "paths_found": int(valid.sum()), "has_los": los,
        "rss_dbm": float(rss_from_gain(gains.sum(), power_dbm)),
        "path_gain": float(gains.sum()), "paths_drawn": len(selected),
        "segments": np.asarray(segments, dtype=np.float32).reshape(-1, 2, 3),
    }


def ground_mesh(ground_z, center_xy, area_size_m, cell_size_m, height_m):
    """Regular XY grid lifted over local terrain; no extrapolation across missing vertices."""
    if not np.isfinite([*center_xy, area_size_m, cell_size_m, height_m]).all():
        raise ValueError("Параметри поверхні мають бути скінченними числами.")
    if min(area_size_m, cell_size_m, height_m) <= 0:
        raise ValueError("Розмір області, крок і висота приймача мають бути додатними.")
    n = int(np.ceil(area_size_m / cell_size_m))
    if n > 80:
        raise ValueError("Занадто дрібна сітка: обери не більше 80 клітин уздовж сторони.")
    x = np.linspace(center_xy[0] - area_size_m / 2, center_xy[0] + area_size_m / 2, n + 1)
    y = np.linspace(center_xy[1] - area_size_m / 2, center_xy[1] + area_size_m / 2, n + 1)
    vertices, lookup = [], np.full((n + 1, n + 1), -1, dtype=int)
    missing = 0
    for j, yy in enumerate(y):
        for i, xx in enumerate(x):
            try:
                z = ground_z(float(xx), float(yy)) + height_m
            except ValueError:
                missing += 1
                continue
            if not np.isfinite(z):
                raise ValueError("Рельєф містить некоректну висоту.")
            lookup[j, i] = len(vertices)
            vertices.append([xx, yy, z])
        if j % 5 == 0 or j == n:
            print(f"Поверхня RSS: рядок {j + 1}/{n + 1}", flush=True)
    faces = []
    for j in range(n):
        for i in range(n):
            a, b = lookup[j, i], lookup[j, i + 1]
            c, d = lookup[j + 1, i], lookup[j + 1, i + 1]
            for triangle in ((a, b, d), (a, d, c)):
                if min(triangle) >= 0:
                    faces.append(triangle)
    if not faces:
        raise ValueError("У вибраній області немає достатнього рельєфу для карти.")
    return np.asarray(vertices, dtype=np.float32), np.asarray(faces, dtype=np.uint32), missing


def above_surface(scene, points):
    """Batch vertical rays reject sample locations below building roofs/ground."""
    import mitsuba as mi

    points = np.asarray(points, dtype=float)
    top = max(xyz(scene.mi_scene.bbox().max)[2], float(points[:, 2].max())) + 100
    origins = mi.Point3f(points[:, 0], points[:, 1], np.full(len(points), top))
    hit = scene.mi_scene.ray_intersect(mi.Ray3f(origins, mi.Vector3f(0, 0, -1)))
    valid = as_numpy(hit.is_valid()).reshape(-1).astype(bool)
    z = as_numpy(hit.p.z).reshape(-1)
    return valid & np.isfinite(z) & (points[:, 2] > z + 0.1)


def refine_outdoor_surface(vertices, faces, is_clear, levels=2):
    """Subdivide mixed outdoor/building cells instead of dropping a whole cell.

    Classify vertices, edge midpoints and centroid. Only retain triangles whose
    seven test locations are all clear. This is a sampled outdoor mask, not exact
    clipping to building footprints; no missing RSS values are interpolated.
    """
    if levels < 0 or int(levels) != levels:
        raise ValueError("Кількість рівнів поділу має бути цілою та невід’ємною.")
    pending = np.asarray(vertices, dtype=np.float64)[np.asarray(faces)]
    accepted, masked = [], 0
    for level in range(int(levels) + 1):
        if not len(pending):
            break
        a, b, c = pending[:, 0], pending[:, 1], pending[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        samples = np.stack([a, b, c, ab, bc, ca, (a + b + c) / 3], axis=1)
        clear = np.asarray(is_clear(samples.reshape(-1, 3)), dtype=bool).reshape(-1, 7)
        if len(clear) != len(pending):
            raise ValueError("Некоректна кількість результатів перевірки поверхні.")
        full = clear.all(axis=1)
        partial = clear.any(axis=1) & ~full
        accepted.append(pending[full])
        masked += int((~clear.any(axis=1)).sum())
        if level == levels:
            masked += int(partial.sum())
            break
        # Refine only mixed cells; fully clear interiors remain unchanged.
        pending = np.stack([
            np.stack([a, ab, ca], axis=1),
            np.stack([ab, b, bc], axis=1),
            np.stack([ca, bc, c], axis=1),
            np.stack([ab, bc, ca], axis=1),
        ], axis=1)[partial].reshape(-1, 3, 3)
    if not accepted or not any(len(triangles) for triangles in accepted):
        raise ValueError("Усі клітини опинилися під будівлями/рельєфом. Зміни область або крок сітки.")
    triangles = np.concatenate(accepted).astype(np.float32)
    vertices, inverse = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    faces = inverse.reshape(-1, 3).astype(np.uint32)
    return vertices, faces, masked


def make_measurement_surface(scene, vertices, faces, boundary_refinement=2):
    import mitsuba as mi

    vertices, faces, masked = refine_outdoor_surface(
        vertices, faces, lambda points: above_surface(scene, points), levels=boundary_refinement)
    # This surface is a measurement surface, not a radio obstacle.
    try:
        mesh = mi.Mesh("palu_rss_measurement", vertex_count=len(vertices), face_count=len(faces),
                       has_vertex_normals=False, has_vertex_texcoords=False)
        params = mi.traverse(mesh)
        params["vertex_positions"] = vertices.ravel()
        params["faces"] = faces.ravel()
        params.update()
    except TypeError as error:
        raise RuntimeError("Не вдалося створити вимірювальну поверхню в цій версії Mitsuba. "
                           "Надішли версії mitsuba та sionna-rt і текст помилки.") from error
    return mesh, vertices, faces, masked


def _signature(chain):
    scene = chain.scene
    return json.dumps({
        "links": list(chain.links), "frequency": scalar(scene.frequency),
        "devices": {name: {"position": xyz(device.position).tolist(),
                            "orientation": xyz(device.orientation).tolist(),
                            "power_dbm": scalar(device.power_dbm) if name in scene.transmitters else None}
                    for name, device in chain.devices.items()},
        "objects": [(name, id(obj)) for name, obj in scene.objects.items()],
        "arrays": [id(scene.tx_array), id(scene.rx_array)],
    }, sort_keys=True)


class NetworkAnalysis:
    """Frozen numeric results and disposable overlays for one chain configuration."""

    def __init__(self, chain):
        import ipywidgets as widgets
        import pythreejs as three

        self.chain, self.scene, self.three = chain, chain.scene, three
        self.signature = _signature(chain)
        self.hops, self.coverage = [], None
        self.stale = False
        self.figures = []
        self.group = three.Group(name="palu_radio_results", children=[])
        self.status = widgets.HTML(value="Виконується розрахунок…")
        self.chain.renderer.scene.add(self.group)
        chain.group.observe(self._invalidate, names="children")
        chain.tower_marker.observe(self._invalidate, names="position")
        chain.renderer.scene.observe(self._scene_changed, names="children")

    def _scene_changed(self, change):
        if self.chain.closed or self.chain.state.get("scene") is not self.scene:
            self._invalidate(change)

    def _invalidate(self, change=None):
        self.stale = True
        self.group.visible = False
        self.status.value = "<b>Результати застаріли:</b> конфігурацію змінено. Повторно запусти analyze_network."

    def check_fresh(self):
        self.chain._active()
        if self.stale or _signature(self.chain) != self.signature:
            self._invalidate()
            raise RuntimeError("Конфігурацію змінено після розрахунку. Перерахуй трасування та RSS.")

    def close(self):
        import matplotlib.pyplot as plt

        self.chain.group.unobserve(self._invalidate, names="children")
        self.chain.tower_marker.unobserve(self._invalidate, names="position")
        self.chain.renderer.scene.unobserve(self._scene_changed, names="children")
        if self.group in self.chain.renderer.scene.children:
            self.chain.renderer.scene.remove(self.group)
        self.stale = True
        self.status.value = "Цей розрахунок замінено новим."
        for figure in self.figures:
            plt.close(figure)

    def draw_paths(self):
        t = self.three
        colors = ("#00e5ff", "#ff66ee", "#80ff33", "#ffd166", "#bb99ff")
        children = []
        for i, hop in enumerate(self.hops):
            if not hop["segments"].size:
                continue
            geometry = t.BufferGeometry(attributes={"position": t.BufferAttribute(
                array=hop["segments"].reshape(-1, 3).astype(np.float32), normalized=False)})
            children.append(t.LineSegments(geometry=geometry, material=t.LineBasicMaterial(color=colors[i % len(colors)]),
                                           frustumCulled=False))
        self.group.children = tuple(children)
        # Hide only the earlier topology line; retain tower/drone/receiver markers.
        for child in self.chain.group.children:
            if isinstance(child, t.Line):
                child.visible = False

    def show_rss(self, vmin=None, vmax=None, opacity=0.6):
        """Draw frozen RSS data, never re-index a RadioMap after restoring transmitters."""
        import matplotlib.pyplot as plt
        from matplotlib.colors import Normalize
        from matplotlib.collections import PolyCollection

        self.check_fresh()
        if self.coverage is None:
            raise RuntimeError("RSS ще не розраховано.")
        data, t = self.coverage, self.three
        rss = data["rss_dbm"]
        finite = np.isfinite(rss)
        if not 0 <= opacity <= 1:
            raise ValueError("Прозорість шару має бути від 0 до 1.")
        auto_scale = vmin is None or vmax is None
        values_finite = rss[finite]
        if vmin is None:
            vmin = float(5 * np.floor(np.percentile(values_finite, 2) / 5)) if len(values_finite) else -110.0
        if vmax is None:
            vmax = float(5 * np.ceil(np.percentile(values_finite, 98) / 5)) if len(values_finite) else -40.0
        if auto_scale and vmax <= vmin:
            vmax = vmin + 5.0
        if not np.isfinite([vmin, vmax]).all() or vmax <= vmin:
            raise ValueError("Для шкали потрібні скінченні vmin < vmax.")
        norm = Normalize(vmin=vmin, vmax=vmax, clip=True)
        cmap = plt.get_cmap("viridis")
        rgb = cmap(norm(np.where(finite, rss, vmin)))[:, :3]
        rgb[~finite] = (0.45, 0.45, 0.45)
        triangles = data["vertices"][data["faces"]]
        geometry = t.BufferGeometry(attributes={
            "position": t.BufferAttribute(array=triangles.reshape(-1, 3).astype(np.float32), normalized=False),
            "color": t.BufferAttribute(array=np.repeat(rgb, 3, axis=0).astype(np.float32), normalized=False),
        })
        mesh = t.Mesh(name="palu_rss_overlay", geometry=geometry,
                      material=t.MeshBasicMaterial(vertexColors="VertexColors", side="DoubleSide",
                                                   transparent=True, opacity=float(opacity), depthWrite=False),
                      frustumCulled=False)
        self.group.children = tuple(child for child in self.group.children if getattr(child, "name", "") != "palu_rss_overlay") + (mesh,)
        fig, ax = plt.subplots(figsize=(8, 7))
        values = np.ma.masked_where(~finite, rss)
        map_cmap = cmap.copy()
        map_cmap.set_bad("#737373")
        collection = PolyCollection(triangles[:, :, :2], array=values, cmap=map_cmap, norm=norm, edgecolors="none")
        ax.add_collection(collection)
        ax.autoscale_view()
        ax.set_aspect("equal")
        ax.set_xlabel("Локальна X, м")
        ax.set_ylabel("Локальна Y, м")
        ax.set_title(f"RSS від останнього дрона · {data['height_agl_m']:g} м над рельєфом\n"
                     "Умовне покриття за наявності сигналу на вході дрона")
        fig.colorbar(collection, ax=ax, label="RSS, dBm", extend="both")
        center = data["target_position"][:2]
        half_size = data["area_size_m"] / 2
        if np.all(np.abs(data["tx_position"][:2] - center) <= half_size):
            ax.plot(*data["tx_position"][:2], marker="^", color="black", label="Останній дрон")
        else:
            ax.text(0.02, 0.02, "Останній дрон за межами цієї області", transform=ax.transAxes,
                    fontsize=9, bbox=dict(facecolor="white", alpha=0.85, edgecolor="none"))
        ax.plot(*data["target_position"][:2], marker="x", color="black", label="Кінцевий приймач")
        ax.set_xlim(center[0] - half_size, center[0] + half_size)
        ax.set_ylim(center[1] - half_size, center[1] + half_size)
        ax.legend(loc="best")
        fig.tight_layout()
        self.figures.append(fig)
        plt.show()
        if auto_scale:
            print(f"Шкала кольорів: {vmin:g} … {vmax:g} dBm (автоматична). Для порівняння сцен задай однакові vmin/vmax.")
        print("Сіре: у цю клітину не потрапили внески знайдених променів; це не доказ абсолютної відсутності сигналу.")
        print("Пропуски: немає рельєфу або клітини відсіяно за перевіркою висоти над будівлями.")
        return fig


def trace_hops(result, max_depth=3, samples_per_src=500_000, diffraction=False, seed=42):
    import sionna.rt as rt

    scene, chain = result.scene, result.chain
    if scalar(scene.tx_array.num_ant) != 1 or scalar(scene.rx_array.num_ant) != 1:
        raise ValueError("Таблиця RSS налаштована на одну антену TX і RX. Для MIMO потрібні ваги передавання/приймання.")
    solver = rt.PathSolver()
    opts = solver_kwargs(solver, dict(max_depth=int(max_depth), samples_per_src=int(samples_per_src),
                                      synthetic_array=True, los=True, specular_reflection=True,
                                      diffuse_reflection=False, refraction=False, diffraction=bool(diffraction), seed=int(seed)))
    hops = []
    for index, (tx_name, rx_name) in enumerate(chain.links, 1):
        tx, rx = chain.devices[tx_name], chain.devices[rx_name]
        print(f"Трасування {index}/{len(chain.links)}: {tx_name} → {rx_name}", flush=True)
        with active_devices(scene, [tx, rx]):
            paths = solver(scene=scene, **opts)
            summary = paths_summary(paths, tx.position, rx.position, scalar(tx.power_dbm))
        summary.update(tx=tx_name, rx=rx_name, power_dbm=scalar(tx.power_dbm),
                       distance_m=float(np.linalg.norm(xyz(tx.position) - xyz(rx.position))))
        hops.append(summary)
        print(f"  Шляхів: {summary['paths_found']}; LOS: {summary['has_los']}; RSS: {summary['rss_dbm']:.2f} dBm", flush=True)
    result.hops = hops
    result.draw_paths()
    print("RSS ланок: сума потужностей шляхів (некогерентна SISO-оцінка), без нормалізації каналу.")
    print("На екрані — до 50 найсильніших шляхів кожної ланки; RSS враховує всі знайдені шляхи.")
    if any(h["paths_found"] == 0 for h in hops[:-1]):
        print("У принаймні одній ланці до останнього дрона не знайдено шляхів. Карта RSS не підтвердить наскрізний зв’язок.")


def average_radio_maps(solver, scene, options, samples_per_tx, batch_size, cells_count, seed):
    """Sample-weighted mean of independent linear path-gain estimates."""
    total, batch_size = int(samples_per_tx), int(batch_size)
    if total < 1 or batch_size < 1:
        raise ValueError("Кількість променів і розмір пакета мають бути додатними.")
    gain = np.zeros(cells_count, dtype=np.float64)
    completed, batch = 0, 0
    seeds = []
    while completed < total:
        count = min(batch_size, total - completed)
        current_seed = int(seed) + batch
        print(f"RSS: пакет {batch + 1}/{int(np.ceil(total / batch_size))}, {count:,} променів", flush=True)
        current = solver(scene=scene, **dict(options, samples_per_tx=count, seed=current_seed))
        current_gain = as_numpy(current.path_gain).copy().reshape(-1)
        if current_gain.size != cells_count:
            raise RuntimeError(f"Розмір карти {current_gain.shape} не відповідає {cells_count} клітинам.")
        if not np.isfinite(current_gain).all() or np.any(current_gain < 0):
            raise ValueError("RadioMapSolver повернув некоректні значення path_gain.")
        gain += current_gain * (count / total)
        del current
        completed += count
        batch += 1
        seeds.append(current_seed)
    return gain, seeds


def compute_last_drone_rss(result, area_size_m=300, cell_size_m=5, height_agl_m=1.5,
                           max_depth=3, samples_per_tx=8_000_000, diffraction=False, seed=42,
                           batch_size=1_000_000, boundary_refinement=2):
    import sionna.rt as rt

    result.check_fresh()
    chain, scene = result.chain, result.scene
    solver = rt.RadioMapSolver()
    if "measurement_surface" not in inspect.signature(solver.__call__).parameters:
        raise RuntimeError("Ця версія RadioMapSolver не підтримує поверхню за рельєфом. Надішли версію sionna-rt.")
    last_tx = chain.devices[chain.links[-1][0]]
    target_rx = chain.devices[chain.links[-1][1]]
    target = xyz(target_rx.position)
    vertices, faces, missing = ground_mesh(chain.terrain.ground_z, target[:2],
                                         float(area_size_m), float(cell_size_m), float(height_agl_m))
    surface, vertices, faces, masked = make_measurement_surface(scene, vertices, faces, boundary_refinement)
    print(f"Карта RSS: {len(faces)} трикутних клітин; пропущених вершин: {missing}; відсіяних клітин: {masked}.", flush=True)
    print(f"Активний лише {last_tx.name}; TX={scalar(last_tx.power_dbm):g} dBm; частота={scalar(scene.frequency)/1e9:g} GHz.", flush=True)
    opts = solver_kwargs(solver, dict(measurement_surface=surface, samples_per_tx=int(samples_per_tx),
                                      max_depth=int(max_depth), los=True, specular_reflection=True,
                                      diffuse_reflection=False, refraction=False, diffraction=bool(diffraction), seed=int(seed)))
    with active_devices(scene, [last_tx]):
        gain, batch_seeds = average_radio_maps(solver, scene, opts, samples_per_tx,
                                               batch_size, len(faces), seed)
        # Snapshot before restoring TXs. Do not retain scene-dependent radio_map.rss.
        rss = rss_from_gain(gain, scalar(last_tx.power_dbm))
    result.coverage = {
        "vertices": vertices.copy(), "faces": faces.copy(), "path_gain": gain,
        "rss_dbm": rss, "tx_name": last_tx.name, "tx_position": xyz(last_tx.position),
        "target_position": target, "power_dbm": scalar(last_tx.power_dbm),
        "frequency_hz": scalar(scene.frequency), "height_agl_m": float(height_agl_m),
        "area_size_m": float(area_size_m), "requested_cell_size_m": float(cell_size_m),
        "samples_per_tx": int(samples_per_tx), "max_depth": int(max_depth),
        "batch_size": int(batch_size), "batch_seeds": batch_seeds,
        "boundary_refinement": int(boundary_refinement),
        "diffraction": bool(diffraction), "refraction": False, "diffuse_reflection": False,
        "receiver_model": "RadioMapSolver ideal isotropic receiver; cell-averaged noncoherent power",
        "assumption": "last drone active; upstream decoding and scheduling not simulated",
        "terrain_sampling": "piecewise-linear terrain grid; adaptive outdoor mask uses vertices, edge midpoints and centroids",
    }
    finite = rss[np.isfinite(rss)]
    if finite.size:
        print(f"RSS у клітинах із внеском променів: {finite.min():.1f} … {finite.max():.1f} dBm.")
    else:
        print("У клітини карти не потрапили внески променів. Спробуй більше samples_per_tx або перевір розміщення.")
    print("Карта — потужність від останнього дрона, без інтерференції інших передавачів.")
    return result.coverage


def analyze_network(chain, area_size_m=300, cell_size_m=5, height_agl_m=1.5,
                    max_depth=3, samples_per_src=500_000, samples_per_tx=8_000_000,
                    diffraction=False, seed=42, vmin=None, vmax=None,
                    batch_size=1_000_000, boundary_refinement=2, opacity=0.6):
    """Trace every hop, draw actual paths, then calculate and show final-drone RSS."""
    from IPython.display import display

    chain._active()
    if not chain.links:
        raise RuntimeError("Спочатку натисни «Побудувати / оновити» в панелі дронів.")
    if max_depth < 0 or samples_per_src < 1 or samples_per_tx < 1:
        raise ValueError("max_depth має бути ≥ 0, кількість променів — ≥ 1.")
    previous = getattr(chain, "radio_analysis", None)
    if previous is not None:
        previous.close()
    result = NetworkAnalysis(chain)
    chain.radio_analysis = result
    display(result.status)
    try:
        try:
            print("Sionna RT:", version("sionna-rt"))
        except PackageNotFoundError:
            print("Sionna RT: версія дистрибутива недоступна.")
        print(f"Модель: LOS + дзеркальні відбиття, max_depth={max_depth}; дифракція={diffraction}.")
        trace_hops(result, max_depth=max_depth, samples_per_src=samples_per_src,
                   diffraction=diffraction, seed=seed)
        compute_last_drone_rss(result, area_size_m=area_size_m, cell_size_m=cell_size_m,
                               height_agl_m=height_agl_m, max_depth=max_depth,
                               samples_per_tx=samples_per_tx, diffraction=diffraction, seed=seed,
                               batch_size=batch_size, boundary_refinement=boundary_refinement)
        result.status.value = "<b>Готово:</b> промені ланцюжка та RSS від останнього дрона. Наскрізну доставку даних не перевірено."
        result.show_rss(vmin=vmin, vmax=vmax, opacity=opacity)
        return result
    except BaseException:
        result.status.value = "<b>Розрахунок не завершено.</b> Дивись помилку нижче."
        raise


def refine_coverage(result, cell_size_m=5, samples_per_tx=8_000_000,
                    batch_size=1_000_000, boundary_refinement=2,
                    vmin=None, vmax=None, opacity=0.6):
    """Recompute only coverage, preserving already traced hops and placed drones.

    Also accepts a NetworkAnalysis instance created before importlib.reload().
    """
    result.check_fresh()
    previous = result.coverage
    if previous is None:
        raise ValueError("Спочатку виконай analyze_network: попередньої карти RSS немає.")
    result.status.value = "Уточнюється карта RSS: дрібніша сітка та межі біля будівель…"
    try:
        compute_last_drone_rss(
            result, area_size_m=previous["area_size_m"], cell_size_m=cell_size_m,
            height_agl_m=previous["height_agl_m"], max_depth=previous["max_depth"],
            samples_per_tx=samples_per_tx, diffraction=previous.get("diffraction", False),
            seed=previous.get("batch_seeds", [42])[0], batch_size=batch_size,
            boundary_refinement=boundary_refinement)
        # Dispatch to the reloaded implementation, even for an older result instance.
        NetworkAnalysis.show_rss(result, vmin=vmin, vmax=vmax, opacity=opacity)
        result.status.value = "<b>Карту RSS оновлено.</b> Промені між вузлами взято з попереднього розрахунку."
        return result
    except BaseException:
        result.status.value = "<b>Оновлення карти не завершено.</b> Дивись помилку нижче."
        raise
