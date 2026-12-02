"""M01 candidate: one static, single-antenna free-space LoS link.

The interface and diagnostic tolerances still require review by 00/02.
Importing this module does not import Sionna or initialise a GPU backend.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass
from importlib.metadata import version
import math
from numbers import Integral, Real
import struct
import sys

C = 299792458.0


def _finite_real(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a finite real number.")
    try:
        value = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{name} is outside the supported numeric range.") from error
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite.")
    return value


def _vector3(value, name: str) -> tuple[float, float, float]:
    if isinstance(value, (str, bytes, Mapping, Set)):
        raise ValueError(f"{name} must contain three ordered real numbers.")
    try:
        values = tuple(value)
    except TypeError as error:
        raise ValueError(f"{name} must contain three real numbers.") from error
    if len(values) != 3:
        raise ValueError(f"{name} must contain exactly three values.")
    return tuple(_finite_real(item, name) for item in values)


def _float32(value: float, name: str) -> float:
    try:
        rounded = struct.unpack("f", struct.pack("f", value))[0]
    except (OverflowError, struct.error) as error:
        raise ValueError(f"{name} cannot be represented by the float32 backend.") from error
    if not math.isfinite(rounded):
        raise ValueError(f"{name} cannot be represented by the float32 backend.")
    return rounded


@dataclass(frozen=True)
class AntennaConfig:
    """One ideal antenna; Euler orientation (alpha, beta, gamma), radians.

    Supported baseline patterns: iso and short dipole. Single linear V/H
    polarisation only. Array size is fixed at 1 x 1; there is no beamforming.
    """

    pattern: str
    polarization: str
    orientation_rad: tuple[float, float, float]

    def __post_init__(self):
        if self.pattern not in ("iso", "dipole"):
            raise ValueError("pattern must be 'iso' or 'dipole' for M01.")
        if self.polarization not in ("V", "H"):
            raise ValueError("polarization must be 'V' or 'H'.")
        orientation_rad = _vector3(self.orientation_rad, "orientation_rad")
        for angle_rad in orientation_rad:
            _float32(angle_rad, "orientation_rad")
        object.__setattr__(self, "orientation_rad", orientation_rad)


@dataclass(frozen=True)
class LinkResult:
    """Own numerical result, independent of Sionna's Paths container.

    Missing path: delay/gain/loss are None. A valid zero-gain path retains
    its delay and measured gain=0; loss is None (no finite logarithmic loss).
    channel_gain_lin = |a|**2 includes the antenna and polarisation responses.
    It is not received power in watts or a network-availability decision.
    """

    has_los_path: bool
    distance_m: float
    delay_s: float | None
    channel_gain_lin: float | None
    channel_loss_db: float | None
    requested_frequency_hz: float
    frequency_hz: float
    tx_pos_m: tuple[float, float, float]
    rx_pos_m: tuple[float, float, float]
    tx_antenna: AntennaConfig
    rx_antenna: AntennaConfig
    seed: int
    backend_variant: str
    versions: tuple[tuple[str, str], ...]


class PropagationBackendError(RuntimeError):
    """Sionna could not compute a trustworthy result; see __cause__."""


def _trace_link(frequency_hz, tx_pos_m, rx_pos_m, tx_antenna, rx_antenna, seed):
    import mitsuba as mi
    from sionna.rt import load_scene, Transmitter, Receiver, PlanarArray, PathSolver

    scene = load_scene()
    scene.frequency = frequency_hz
    for attribute, antenna in (("tx_array", tx_antenna), ("rx_array", rx_antenna)):
        setattr(scene, attribute, PlanarArray(
            num_rows=1, num_cols=1, vertical_spacing=0.5,
            horizontal_spacing=0.5, pattern=antenna.pattern,
            polarization=antenna.polarization, polarization_model="tr38901_2",
        ))
    scene.add(Transmitter(name="TX", position=tx_pos_m,
                          orientation=tx_antenna.orientation_rad))
    scene.add(Receiver(name="RX", position=rx_pos_m,
                       orientation=rx_antenna.orientation_rad))
    paths = PathSolver(deterministic=True)(
        scene=scene, synthetic_array=True, max_depth=0, los=True,
        specular_reflection=False, diffuse_reflection=False, refraction=False,
        diffraction=False, edge_diffraction=False, seed=seed,
    )
    versions = (("python", sys.version.split()[0]),) + tuple(
        (name, version(name)) for name in ("sionna-rt", "mitsuba", "drjit", "numpy")
    )
    return paths, float(scene.frequency[0]), mi.variant(), versions


def _path_metrics(paths) -> tuple[float, float, float | None] | None:
    import numpy as np

    valid_paths = np.asarray(paths.valid.numpy(), dtype=bool)
    a_lin, tau_s = paths.cir(normalize_delays=False, out_type="numpy")
    num_paths = tau_s.shape[-1]
    if tau_s.shape != (1, 1, num_paths) or a_lin.shape != (1, 1, 1, 1, num_paths, 1):
        raise PropagationBackendError("Unexpected CIR shape for a single-antenna link.")
    if valid_paths.shape not in ((1, 1, num_paths), (1, 1, 1, 1, num_paths)):
        raise PropagationBackendError("Unexpected paths.valid shape.")

    # a: rx, rx_ant, tx, tx_ant, paths, time; tau: rx, tx, paths.
    coefficients_lin = a_lin[0, 0, 0, 0, :, 0]
    delays_s = tau_s[0, 0, :]
    flags = valid_paths.reshape(num_paths)
    if np.any(flags & ~np.isfinite(delays_s)):
        raise PropagationBackendError("A valid path has a non-finite delay.")
    usable = flags & np.isfinite(delays_s) & (delays_s >= 0)
    count = np.count_nonzero(usable)
    if count == 0:
        return None
    if count != 1:
        raise PropagationBackendError("LoS-only calculation returned multiple valid paths.")
    coefficient_lin = coefficients_lin[usable].item()
    if not np.isfinite(coefficient_lin):
        raise PropagationBackendError("A valid path has a non-finite coefficient.")
    gain_lin = float(abs(complex(coefficient_lin)) ** 2)
    if not math.isfinite(gain_lin):
        raise PropagationBackendError("Channel gain is not finite.")
    loss_db = -10.0 * math.log10(gain_lin) if gain_lin > 0 else None
    return float(delays_s[usable].item()), gain_lin, loss_db


def radiolink_calc(
    frequency_hz: float,
    tx_pos_m,
    rx_pos_m,
    *,
    tx_antenna: AntennaConfig,
    rx_antenna: AntennaConfig,
    seed: int = 42,
) -> LinkResult:
    """Calculate a stationary LoS link in an empty scene (candidate contract).

    Coordinates are metres in one right-handed Cartesian frame, Z up.
    Frequency is Hz. Invalid inputs raise ValueError before backend startup.
    Backend/import failures raise PropagationBackendError with their cause.
    No path is a successful calculation with has_los_path=False, not a crash.
    Inputs must remain distinct and finite at backend float32 precision.
    Far-field applicability and physical ranges require separate review.
    """
    frequency_hz = _finite_real(frequency_hz, "frequency_hz")
    if frequency_hz <= 0 or _float32(frequency_hz, "frequency_hz") <= 0:
        raise ValueError("frequency_hz must be positive at backend precision.")
    tx_pos_m = _vector3(tx_pos_m, "tx_pos_m")
    rx_pos_m = _vector3(rx_pos_m, "rx_pos_m")
    distance_m = math.dist(tx_pos_m, rx_pos_m)
    if not math.isfinite(distance_m) or distance_m <= 0:
        raise ValueError("TX/RX distance must be finite and positive.")
    tx_backend_m = tuple(_float32(x, "tx_pos_m") for x in tx_pos_m)
    rx_backend_m = tuple(_float32(x, "rx_pos_m") for x in rx_pos_m)
    if tx_backend_m == rx_backend_m:
        raise ValueError("TX/RX positions coincide at backend float32 precision.")
    if not isinstance(tx_antenna, AntennaConfig) or not isinstance(rx_antenna, AntennaConfig):
        raise ValueError("Explicit AntennaConfig is required for TX and RX.")
    if isinstance(seed, bool) or not isinstance(seed, Integral) or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be an integer in [0, 2**32 - 1].")
    seed = int(seed)
    try:
        paths, effective_frequency_hz, variant, versions = _trace_link(
            frequency_hz, tx_pos_m, rx_pos_m, tx_antenna, rx_antenna, seed,
        )
        metrics = _path_metrics(paths)
    except PropagationBackendError:
        raise
    except Exception as error:
        raise PropagationBackendError("Sionna RT calculation failed; inspect the cause.") from error
    delay_s, gain_lin, loss_db = metrics if metrics is not None else (None, None, None)
    return LinkResult(
        has_los_path=metrics is not None, distance_m=distance_m,
        delay_s=delay_s, channel_gain_lin=gain_lin, channel_loss_db=loss_db,
        requested_frequency_hz=frequency_hz, frequency_hz=effective_frequency_hz,
        tx_pos_m=tx_pos_m, rx_pos_m=rx_pos_m,
        tx_antenna=tx_antenna, rx_antenna=rx_antenna, seed=seed,
        backend_variant=variant, versions=versions,
    )
