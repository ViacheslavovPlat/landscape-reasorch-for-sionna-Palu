"""Interactive placement of a tower TX and an adjustable chain of UAV relays.

Run inside the existing Palu notebook after open_scene has populated
current_scene. Graphics use the existing pythreejs viewer; actual radio
devices are added to the Sionna scene. Lines represent the intended topology,
not ray-traced paths. No end-to-end relay performance is calculated here.
"""

from pathlib import Path
import traceback

import numpy as np


def xyz(value):
    if hasattr(value, "numpy"):
        value = value.numpy()
    result = np.asarray(value, dtype=float).reshape(-1)
    if result.size != 3 or not np.isfinite(result).all():
        raise ValueError("Очікуються три скінченні координати x, y, z.")
    return result


class Terrain:
    """Interpolate ground Z from the same local-coordinate PLY files as tower."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.cache = {}

    def ground_z(self, x, y):
        import trimesh

        if not np.isfinite([x, y]).all():
            raise ValueError("Координати мають бути скінченними числами.")
        point = np.array([x, y])
        found_files = []
        for name in ("terrain.ply", "terrain_perimeter.ply", "terrain_patches.ply"):
            path = self.folder / name
            if not path.is_file():
                continue
            found_files.append(name)
            if name not in self.cache:
                mesh = trimesh.load(str(path), force="mesh", process=False)
                tri = np.asarray(mesh.vertices, dtype=float)[mesh.faces]
                self.cache[name] = (tri, tri[:, :, :2].min(1), tri[:, :, :2].max(1))
            tri, lo, hi = self.cache[name]
            indices = np.flatnonzero(
                ((point >= lo - 1e-7) & (point <= hi + 1e-7)).all(1)
            )
            for index in indices:
                t = tri[index]
                a, b = t[1, :2] - t[0, :2], t[2, :2] - t[0, :2]
                matrix = np.column_stack([a, b])
                if abs(np.linalg.det(matrix)) < 1e-12:
                    continue
                u, v = np.linalg.solve(matrix, point - t[0, :2])
                if min(u, v, 1 - u - v) >= -1e-7:
                    return float(t[0, 2] + u * (t[1, 2] - t[0, 2])
                                 + v * (t[2, 2] - t[0, 2]))
        if not found_files:
            raise FileNotFoundError(f"Немає terrain*.ply у {self.folder}")
        raise ValueError(f"Немає рельєфу під x={x:.2f}, y={y:.2f}. Вибери іншу точку.")


def plan_chain(tower, target_xy, fractions, heights_agl, ground_z, rx_height=1.5):
    """Pure placement logic; validates before any scene mutation."""
    tower = xyz(tower)
    target_xy = np.asarray(target_xy, dtype=float).reshape(-1)
    fractions = np.asarray(fractions, dtype=float).reshape(-1)
    heights_agl = np.asarray(heights_agl, dtype=float).reshape(-1)
    if target_xy.size != 2 or not np.isfinite(target_xy).all():
        raise ValueError("Потрібні локальні x та y кінцевої точки.")
    if len(fractions) < 1 or len(fractions) != len(heights_agl):
        raise ValueError("Для кожного дрона потрібні позиція та висота.")
    if (not np.isfinite(fractions).all() or not np.isfinite(heights_agl).all()
            or np.any(heights_agl <= 0)):
        raise ValueError("Висоти мають бути додатними скінченними числами.")
    if (np.any(fractions <= 0) or np.any(fractions >= 1)
            or np.any(np.diff(fractions) <= 0)):
        raise ValueError("Позиції дронів мають зростати від вишки до цілі: 0 < 1-й < 2-й < … < 100%.")
    if not np.isfinite(rx_height) or rx_height <= 0:
        raise ValueError("Висота кінцевого приймача має бути додатною.")
    if np.linalg.norm(target_xy - tower[:2]) < 1:
        raise ValueError("Кінцева точка має бути хоча б за 1 м від вишки.")
    drones = []
    for fraction, height in zip(fractions, heights_agl):
        xy = tower[:2] + fraction * (target_xy - tower[:2])
        drones.append(np.array([*xy, ground_z(*xy) + height], dtype=float))
    target = np.array([*target_xy, ground_z(*target_xy) + rx_height], dtype=float)
    return drones, target


class DroneChain:
    def __init__(self, state, folder, height_slider=None, count=3,
                 tower_power_dbm=30.0, drone_power_dbm=20.0):
        import ipywidgets as widgets
        import pythreejs as three
        import sionna.rt as rt

        self.w, self.three, self.rt = widgets, three, rt
        if not 1 <= int(count) <= 12:
            raise ValueError("Кількість дронів: від 1 до 12.")
        if not np.isfinite([tower_power_dbm, drone_power_dbm]).all():
            raise ValueError("Потужності мають бути скінченними числами.")
        self.state = state
        self.scene = state.get("scene")
        if self.scene is None or "tower_info" not in state:
            raise RuntimeError("Спочатку відкрий сцену з вишкою: потрібні scene і tower_info у current_scene.")
        self.viewer = getattr(self.scene, "_preview_widget", None)
        self.renderer = getattr(self.viewer, "_renderer", None)
        if self.renderer is None or not hasattr(self.renderer, "scene"):
            raise RuntimeError("Не знайдено pythreejs-переглядач. Спочатку відкрий сцену.")
        self.height_slider = height_slider
        self.terrain = Terrain(folder)
        self.tower_power_dbm = float(tower_power_dbm)
        self.drone_power_dbm = float(drone_power_dbm)
        self.devices = {}
        self.links = []
        self.nodes = []
        self.target_xy = None
        self.closed = False
        self.prefix = "palu_chain_"
        self.output = widgets.Output()
        self.status = widgets.HTML()
        self.select = widgets.ToggleButton(description="Вибрати ціль", icon="crosshairs")
        self.count = widgets.BoundedIntText(value=int(count), min=1, max=12, description="Дронів:")
        self.rx_height = widgets.BoundedFloatText(value=1.5, min=0.1, max=20, description="RX над землею:", style={"description_width": "initial"})
        self.x_input = widgets.FloatText(description="Ціль X, м:")
        self.y_input = widgets.FloatText(description="Ціль Y, м:")
        self.apply_xy = widgets.Button(description="Взяти X/Y")
        self.build_button = widgets.Button(description="Побудувати / оновити", button_style="primary")
        self.focus_button = widgets.Button(description="Показати ланцюжок")
        self.rows_box = widgets.VBox()
        self.rows = []
        self._make_rows()
        self.count.observe(self._make_rows, names="value")
        self.select.observe(self._select_changed, names="value")
        self.build_button.on_click(lambda _: self._guard(self.build))
        self.focus_button.on_click(lambda _: self._guard(self.focus))
        self.apply_xy.on_click(lambda _: self._guard(lambda: self.set_target(self.x_input.value, self.y_input.value)))
        self.group = three.Group(name="palu_chain_visuals", children=[])
        self.renderer.scene.add(self.group)
        self.picker = three.Picker(controlling=self.renderer.scene, event="dblclick")
        self.renderer.controls = tuple(self.renderer.controls) + (self.picker,)
        self.picker.observe(self._picked, names="point")
        self.tower_marker = self._sphere(self._tower_position(), "#ff3b30", 3.0)
        self.group.children = (self.tower_marker,)
        self.tower_tx = self._device(self.prefix + "tower_tx", self._tower_position(), True, self.tower_power_dbm)
        for attr in ("tx_array", "rx_array"):
            if getattr(self.scene, attr) is None:
                setattr(self.scene, attr, rt.PlanarArray(
                    num_rows=1, num_cols=1, vertical_spacing=0.5,
                    horizontal_spacing=0.5, pattern="iso", polarization="V"))
        if height_slider is not None:
            height_slider.observe(self._height_changed, names="value")
        self.ui = widgets.VBox([
            widgets.HTML("<b>Вишка → дрони → приймач у зоні руйнувань</b><br>"
                         "1. Натисни «Вибрати ціль» і двічі клацни по землі біля руйнувань. "
                         "Або введи локальні X/Y та натисни «Взяти X/Y».<br>"
                         "2. Задай кількість, висоти та позиції дронів. Натисни «Побудувати / оновити»."),
            widgets.HBox([self.select, self.count]),
            widgets.HBox([self.x_input, self.y_input, self.apply_xy]),
            self.status, self.rows_box, self.rx_height,
            widgets.HBox([self.build_button, self.focus_button]),
            widgets.HTML("Висоти дронів — над місцевим рельєфом. Позиція — % відстані від вишки до цілі.<br>"
                         "Лінії показують запланований ланцюжок; якість зв’язку ще не розрахована. "
                         "Маркери збільшено для видимості.<br>"
                         f"Умовні потужності: вишка {self.tower_power_dbm:g} dBm, "
                         f"кожен дрон {self.drone_power_dbm:g} dBm. Частота сцени збережена."),
            self.output,
        ])
        self.status.value = "Передавач додано на верхівку вишки. Кінцева точка ще не вибрана."

    def _active(self):
        if self.closed or self.state.get("scene") is not self.scene:
            raise RuntimeError("Сцену змінено. Повторно запусти install_drone_chain для відкритої сцени.")

    def _guard(self, action):
        with self.output:
            self.output.clear_output(wait=True)
            try:
                self._active()
                action()
            except Exception:
                traceback.print_exc()

    def _tower_position(self, new_height=None):
        info = self.state["tower_info"]
        height = (new_height if new_height is not None else
                  self.height_slider.value if self.height_slider is not None else info["height_m"])
        return xyz([info["x_local_m"], info["y_local_m"], info["base_z_m"] + float(height)])

    def _device(self, name, position, transmit, power=None):
        existing = self.scene.get(name)
        if existing is not None and name not in self.devices:
            raise ValueError(f"У сцені вже є сторонній об’єкт {name}. Обери інше ім’я або прибери конфлікт.")
        cls = self.rt.Transmitter if transmit else self.rt.Receiver
        if existing is None:
            kwargs = dict(name=name, position=xyz(position).tolist())
            if transmit:
                kwargs["power_dbm"] = float(power)
            existing = cls(**kwargs)
            self.scene.add(existing)
        else:
            existing.position = xyz(position).tolist()
            if transmit:
                existing.power_dbm = float(power)
        self.devices[name] = existing
        return existing

    def _sphere(self, position, color, radius):
        t = self.three
        return t.Mesh(geometry=t.SphereGeometry(radius=radius, widthSegments=12, heightSegments=8),
                      material=t.MeshBasicMaterial(color=color), position=tuple(xyz(position)), frustumCulled=False)

    def _drone(self, position):
        t = self.three
        material = t.MeshBasicMaterial(color="#ffb000")
        children = [t.Mesh(geometry=t.BoxGeometry(width=7, height=0.5, depth=0.5), material=material),
                    t.Mesh(geometry=t.BoxGeometry(width=0.5, height=7, depth=0.5), material=material),
                    self._sphere((0, 0, 0), "#ffffff", 1.4)]
        for x, y in ((-3.5, 0), (3.5, 0), (0, -3.5), (0, 3.5)):
            children.append(self._sphere((x, y, 0), "#ffb000", 1.3))
        return t.Group(children=children, position=tuple(xyz(position)))

    def _make_rows(self, change=None):
        old_heights = [h.value for _, h in self.rows]
        n = self.count.value
        self.rows = []
        rows = []
        for i in range(n):
            fraction = self.w.FloatSlider(value=100 * (i + 1) / (n + 1), min=1, max=99,
                                          step=0.5, description=f"Дрон {i + 1}, %:", continuous_update=False)
            height = self.w.FloatSlider(value=old_heights[i] if i < len(old_heights) else 60,
                                        min=10, max=300, step=1, description="Висота, м:", continuous_update=False)
            self.rows.append((fraction, height))
            rows.append(self.w.HBox([fraction, height]))
        self.rows_box.children = tuple(rows)

    def _select_changed(self, change):
        if change["new"]:
            self.status.value = "Двічі клацни по землі біля зруйнованих будівель у вже відкритій сцені."

    def _picked(self, change):
        if not self.select.value or self.closed:
            return
        if self.picker.object is None:
            return
        self._guard(lambda: self.set_target(*xyz(change["new"])[:2]))

    def set_target(self, x, y):
        self._active()
        z = self.terrain.ground_z(float(x), float(y))
        self.target_xy = (float(x), float(y))
        self.x_input.value, self.y_input.value = self.target_xy
        self.select.value = False
        self.status.value = (f"Ціль: X={x:.2f}, Y={y:.2f}; земля Z={z:.2f} м. "
                             "Натисни «Побудувати / оновити», щоб застосувати.")

    def _check_clearance(self, position, label):
        """Reject devices embedded in a roof/building in the radio scene."""
        import mitsuba as mi

        pos = xyz(position)
        mi_scene = self.scene.mi_scene
        top = max(xyz(mi_scene.bbox().max)[2], pos[2]) + 100.0
        hit = mi_scene.ray_intersect(mi.Ray3f(
            mi.Point3f(float(pos[0]), float(pos[1]), float(top)), mi.Vector3f(0, 0, -1)))
        valid = np.asarray(hit.is_valid().numpy()).reshape(-1)
        if valid.size and bool(valid[0]):
            surface_z = xyz(hit.p)[2]
            if pos[2] <= surface_z + 0.1:
                raise ValueError(f"{label}: пристрій під поверхнею будівлі/рельєфу "
                                 f"(Z пристрою {pos[2]:.1f}, поверхня {surface_z:.1f} м). "
                                 "Підніми дрон або зміни його позицію; приймач постав на відкритій землі.")

    def build(self):
        self._active()
        if self.target_xy is None:
            raise ValueError("Спочатку вибери кінцеву точку біля руйнувань.")
        tower = self._tower_position()
        drones, target = plan_chain(tower, self.target_xy,
                                   [f.value / 100 for f, _ in self.rows],
                                   [h.value for _, h in self.rows], self.terrain.ground_z,
                                   self.rx_height.value)
        for i, pos in enumerate(drones, 1):
            self._check_clearance(pos, f"Дрон {i}")
        self._check_clearance(target, "Кінцевий приймач")
        expected = {self.prefix + "tower_tx", self.prefix + "target_rx"}
        for i in range(1, len(drones) + 1):
            expected.update({self.prefix + f"drone_{i}_rx", self.prefix + f"drone_{i}_tx"})
        for name in expected:
            if self.scene.get(name) is not None and name not in self.devices:
                raise ValueError(f"Конфлікт імені {name}. Наявний об’єкт не змінено.")
        self.tower_tx.position = tower.tolist()
        previous_tx = self.tower_tx.name
        links = []
        for i, pos in enumerate(drones, 1):
            rx = self._device(self.prefix + f"drone_{i}_rx", pos, False)
            tx = self._device(self.prefix + f"drone_{i}_tx", pos, True, self.drone_power_dbm)
            links.append((previous_tx, rx.name))
            previous_tx = tx.name
        target_rx = self._device(self.prefix + "target_rx", target, False)
        links.append((previous_tx, target_rx.name))
        for name in set(self.devices) - expected:
            if self.scene.get(name) is self.devices[name]:
                self.scene.remove(name)
            del self.devices[name]
        self.links = links
        self.nodes = [tower, *drones, target]
        self._draw()
        print(f"Створено {len(drones)} дронів; окремих радіоланок: {len(self.links)}.")
        for i, (start, end) in enumerate(self.links, 1):
            distance = np.linalg.norm(self.nodes[i] - self.nodes[i - 1])
            print(f"{i}. {start} → {end}: {distance:.1f} м")
        print("Лінії — план маршруту. LOS, прийнята потужність і SNR ще не обчислені.")
        self.status.value = "Ланцюжок створено. Після зміни його налаштувань натисни «Побудувати / оновити»."

    def _draw(self):
        t = self.three
        self.tower_marker.position = tuple(self._tower_position())
        children = [self.tower_marker]
        if self.nodes:
            children.extend(self._drone(pos) for pos in self.nodes[1:-1])
            children.append(self._sphere(self.nodes[-1], "#00ff88", 2.5))
            geometry = t.BufferGeometry(attributes={"position": t.BufferAttribute(
                array=np.asarray(self.nodes, dtype=np.float32), normalized=False)})
            children.append(t.Line(geometry=geometry, material=t.LineBasicMaterial(color="#ffb000"), frustumCulled=False))
        self.group.children = tuple(children)

    def _height_changed(self, change):
        if self.closed or self.state.get("scene") is not self.scene:
            return
        self._guard(lambda: self._sync_tower(change["new"]))

    def _sync_tower(self, height):
        position = self._tower_position(height)
        self.tower_tx.position = position.tolist()
        self.tower_marker.position = tuple(position)
        if self.nodes:
            self.nodes[0] = position
            self._draw()
        print("Передавач переміщено на нову верхівку вишки. Радіоланки потребують нового розрахунку.")

    def focus(self):
        self._active()
        points = np.asarray(self.nodes if self.nodes else [self._tower_position()])
        center = (points.min(0) + points.max(0)) / 2
        span = max(80.0, float(np.linalg.norm(points.max(0) - points.min(0))))
        position = center + np.array([0.6 * span, -span, 0.8 * span])
        self.viewer._orbit.target = tuple(center)
        self.viewer._camera.position = tuple(position)
        self.viewer._orbit.exec_three_obj_method("update")

    def snapshot(self):
        """Return JSON-ready coordinates and explicit hop names for later simulations."""
        return {"status": "placement_only_not_radio_validated",
                "frequency_hz": float(np.asarray(self.scene.frequency).reshape(-1)[0]),
                "tower_power_dbm": self.tower_power_dbm,
                "drone_power_dbm": self.drone_power_dbm,
                "devices": {name: xyz(device.position).tolist() for name, device in self.devices.items()},
                "links": [list(link) for link in self.links]}

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.height_slider is not None:
            self.height_slider.unobserve(self._height_changed, names="value")
        self.picker.unobserve(self._picked, names="point")
        self.renderer.controls = tuple(c for c in self.renderer.controls if c is not self.picker)
        self.renderer.scene.remove(self.group)
        for name, device in self.devices.items():
            if self.scene.get(name) is device:
                self.scene.remove(name)
        for button in (self.select, self.build_button, self.focus_button, self.apply_xy):
            button.disabled = True
        self.status.value = "Цю панель вимкнено. Користуйся новою панеллю."


def install_drone_chain(current_scene, folder, height_slider=None, count=3,
                        tower_power_dbm=30.0, drone_power_dbm=20.0):
    """Install into the currently open scene; rerunning removes this helper's old devices."""
    from IPython.display import display

    previous = current_scene.get("drone_chain")
    if previous is not None:
        previous.close()
    app = DroneChain(current_scene, folder, height_slider=height_slider, count=count,
                     tower_power_dbm=tower_power_dbm, drone_power_dbm=drone_power_dbm)
    current_scene["drone_chain"] = app
    display(app.ui)
    return app
