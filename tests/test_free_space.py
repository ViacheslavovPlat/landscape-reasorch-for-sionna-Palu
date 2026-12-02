"""Fast contract/decoding tests. No Sionna import or GPU calculation."""

from dataclasses import FrozenInstanceError, asdict
import json
import subprocess
import sys

import numpy as np
import pytest

from drone_sim.propagation import free_space as fs


def antenna():
    return fs.AntennaConfig("iso", "V", (0, 0, 0))


def calculate(**overrides):
    inputs = dict(frequency_hz=3.5e9, tx_pos_m=(0, 0, 0), rx_pos_m=(100, 0, 0),
                  tx_antenna=antenna(), rx_antenna=antenna(), seed=42)
    inputs.update(overrides)
    return fs.radiolink_calc(**inputs)


@pytest.mark.parametrize("overrides", [
    {"frequency_hz": value} for value in (0, -1, float("nan"), float("inf"),
                                         "3500000000", True, 1e300, 1e-300)
] + [
    {key: value} for key in ("tx_pos_m", "rx_pos_m")
    for value in (None, "000", (0, 1), (0, 1, 2, 3), (0, "1", 2),
                  (0, float("nan"), 0), (float("inf"), 0, 0), (True, 1, 2),
                  {0, 1, 2}, {"x": 0, "y": 0, "z": 0}, (1e300, 0, 0))
] + [
    {"rx_pos_m": (0, 0, 0)},
    {"tx_pos_m": (2**24, 0, 0), "rx_pos_m": (2**24 + 1, 0, 0)},
    {"tx_antenna": None}, {"rx_antenna": "iso"},
] + [{"seed": value} for value in (-1, 2**32, True, 1.5, "42")])
def test_invalid_inputs_fail_before_backend(monkeypatch, overrides):
    def forbidden(*args):
        pytest.fail("Invalid input reached the backend")
    monkeypatch.setattr(fs, "_trace_link", forbidden)
    with pytest.raises(ValueError):
        calculate(**overrides)


@pytest.mark.parametrize("overrides", [
    {"pattern": "unknown"}, {"polarization": "v"},
    {"orientation_rad": (0, 0)}, {"orientation_rad": (0, float("nan"), 0)},
    {"orientation_rad": (0, 1e300, 0)},
])
def test_antenna_contract(overrides):
    inputs = dict(pattern="iso", polarization="V", orientation_rad=(0, 0, 0))
    inputs.update(overrides)
    with pytest.raises(ValueError):
        fs.AntennaConfig(**inputs)


class Flags:
    def __init__(self, values):
        self.values = np.asarray(values, dtype=bool)

    def numpy(self):
        return self.values


class FakePaths:
    def __init__(self, flags, delays_s, coefficients_lin, explicit_antennas=False):
        self.valid = Flags(np.asarray(flags).reshape(
            (1, 1, 1, 1, -1) if explicit_antennas else (1, 1, -1)))
        self.delays_s = np.asarray(delays_s).reshape(1, 1, -1)
        self.coefficients_lin = np.asarray(coefficients_lin, dtype=complex).reshape(1, 1, 1, 1, -1, 1)

    def cir(self, *, normalize_delays, out_type):
        assert normalize_delays is False and out_type == "numpy"
        return self.coefficients_lin, self.delays_s


def install_paths(monkeypatch, paths):
    monkeypatch.setattr(fs, "_trace_link", lambda *args: (
        paths, 3.5e9, "fake-test-backend", (("backend", "test-double"),),
    ))


@pytest.mark.parametrize("explicit_antennas", [False, True])
def test_complex_coefficient_and_placeholder_masks(monkeypatch, explicit_antennas):
    install_paths(monkeypatch, FakePaths(
        [False, True, True], [-1, 100 / 299792458.0, -1],
        [complex(float("nan"), 0), 3 + 4j, 0], explicit_antennas,
    ))
    result = calculate()
    assert result.has_los_path
    assert result.distance_m == 100
    assert result.delay_s == pytest.approx(100 / 299792458.0)
    assert result.channel_gain_lin == 25
    assert result.channel_loss_db == pytest.approx(-13.979400086720377)
    assert result.backend_variant == "fake-test-backend"
    json.dumps(asdict(result), allow_nan=False)
    with pytest.raises(FrozenInstanceError):
        result.delay_s = 0


@pytest.mark.parametrize("paths", [
    FakePaths([], [], []),
    FakePaths([False], [-1], [0]),
])
def test_absent_path_is_not_zero_gain_or_backend_failure(monkeypatch, paths):
    install_paths(monkeypatch, paths)
    result = calculate()
    assert result.has_los_path is False
    assert result.delay_s is None
    assert result.channel_gain_lin is None
    assert result.channel_loss_db is None


def test_valid_zero_response_retains_geometric_path(monkeypatch):
    install_paths(monkeypatch, FakePaths([True], [1e-7], [0]))
    result = calculate()
    assert result.has_los_path is True
    assert result.delay_s == 1e-7
    assert result.channel_gain_lin == 0
    assert result.channel_loss_db is None


@pytest.mark.parametrize("paths", [
    FakePaths([True], [float("nan")], [1]),
    FakePaths([True], [1e-7], [complex(float("inf"), 0)]),
    FakePaths([True, True], [1e-7, 2e-7], [1, 1]),
])
def test_untrustworthy_backend_result_is_an_error(monkeypatch, paths):
    install_paths(monkeypatch, paths)
    with pytest.raises(fs.PropagationBackendError):
        calculate()


def test_backend_failure_keeps_cause(monkeypatch):
    failure = RuntimeError("example solver failure")
    def fail(*args):
        raise failure
    monkeypatch.setattr(fs, "_trace_link", fail)
    with pytest.raises(fs.PropagationBackendError) as caught:
        calculate()
    assert caught.value.__cause__ is failure


def test_import_does_not_start_sionna():
    code = ("import sys; import drone_sim.propagation.free_space; "
            "assert 'sionna.rt' not in sys.modules; assert 'mitsuba' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True)
