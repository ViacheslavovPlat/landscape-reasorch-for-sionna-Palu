from typing import Optional

import sionna.rt as rt
import mitsuba as mi
from sionna.rt import ITURadioMaterial, SceneObject

class SceneBuilder:
    def __init__(self,
                 name_prefix: str | None,
                 material: ITURadioMaterial,
                 count: int = 0,
                 fname: Optional[str] = None,
                 c_pos: Optional[mi.Point3f] = (0,0,0)
                 )