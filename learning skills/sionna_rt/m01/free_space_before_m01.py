import io
from typing import Optional, Union

from sionna.rt import load_scene, Transmitter, Receiver, Scene, PlanarArray
from mitsuba import Point3f
import drjit as dr

def radiolink_calc(frequency_hz:float,tx_pos:Point3f,rx_pos:Point3f):
    if(
        frequency_hz > 0 and
        dr.all(dr.isfinite(tx_pos)) and
        dr.all(dr.isfinite(rx_pos)) and
        not dr.all(tx_pos == rx_pos)
    ):
        scene = load_scene(init_empty_scene())



def init_transmitter_and_reciever(
        scene: Scene,
        tx_pos: Point3f,
        rx_pos: Point3f,

        # Настройки внутренней сетки антенн для Передатчика (TX)
        tx_num_rows: int = 1,
        tx_num_cols: int = 1,
        tx_vertical_spacing: float = 0.5,
        tx_horizontal_spacing: float = 0.5,
        tx_antenna_pattern: str = "dipole",
        tx_polarization: str = "v",

        # Настройки внутренней сетки антенн для Приемника (RX)
        rx_num_rows: int = 1,
        rx_num_cols: int = 1,
        rx_vertical_spacing: float = 0.5,
        rx_horizontal_spacing: float = 0.5,
        rx_antenna_pattern: str = "dipole",
        rx_polarization: str = "v",

        # Ориентация самих устройств на 3D сцене
        tx_orientation: Optional[Union[list, tuple]] = None,
        rx_orientation: Optional[Union[list, tuple]] = None
)->tuple[Transmitter,Receiver] | None:
    scene.tx_array = PlanarArray(
        num_cols=tx_num_cols,
        num_rows=tx_num_rows,
        vertical_spacing=tx_vertical_spacing,
        horizontal_spacing=tx_horizontal_spacing,
        pattern=tx_antenna_pattern,
        polarization=tx_polarization,
    )
    scene.rx_array = PlanarArray(
        num_cols=rx_num_cols,
        num_rows=rx_num_rows,
        vertical_spacing=rx_vertical_spacing,
        horizontal_spacing=rx_horizontal_spacing,
        pattern=rx_antenna_pattern,
        polarization=rx_polarization,
    )
    tx = Transmitter(name="TX",position=tx_pos,orientation=tx_orientation,)
    rx = Receiver(name="RX",position=rx_pos,orientation=rx_orientation)

    scene.add(tx)
    scene.add(rx)

    return tx, rx


def init_empty_scene()->io.StringIO:
    empty_scene_xml = ("<scene version='3.0.0'>\n>"
                       "</scene>")
    return io.StringIO(empty_scene_xml)