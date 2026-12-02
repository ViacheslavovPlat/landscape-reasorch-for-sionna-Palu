"""Opt-in real Sionna integration; diagnostic tolerances, not 02 acceptance."""

import math
import os
from pathlib import Path
import runpy

import pytest

from drone_sim.propagation.free_space import AntennaConfig, radiolink_calc

pytestmark = pytest.mark.skipif(
    os.environ.get("DRONE_SIM_RUN_SIONNA") != "1",
    reason="Set DRONE_SIM_RUN_SIONNA=1 to execute the actual Sionna backend.",
)


@pytest.mark.parametrize("tx_pos_m,rx_pos_m,frequency_hz,pattern", [
    ((0, 0, 0), (100, 0, 0), 3.5e9, "iso"),
    ((0, 0, 0), (200, 0, 0), 3.5e9, "dipole"),
    ((10, -20, 5), (13, -16, 5), 1e9, "iso"),
    ((1, 2, 3), (101, 2, 103), 3.5e9, "dipole"),
])
def test_against_friis(tx_pos_m, rx_pos_m, frequency_hz, pattern):
    antenna = AntennaConfig(pattern, "V", (0, 0, 0))
    result = radiolink_calc(frequency_hz, tx_pos_m, rx_pos_m,
                           tx_antenna=antenna, rx_antenna=antenna)
    delta_m = [rx - tx for tx, rx in zip(tx_pos_m, rx_pos_m)]
    distance_m = math.sqrt(sum(x * x for x in delta_m))
    reference_delay_s = distance_m / 299792458.0
    reference_gain_lin = (299792458.0 / (4 * math.pi * frequency_hz * distance_m)) ** 2
    antenna_gain_lin = 1 if pattern == "iso" else 1.5 * (1 - (delta_m[2] / distance_m) ** 2)
    reference_gain_lin *= antenna_gain_lin**2
    reference_loss_db = -10 * math.log10(reference_gain_lin)
    assert result.has_los_path
    assert result.delay_s == pytest.approx(reference_delay_s, rel=1e-5, abs=1e-12)
    assert result.channel_gain_lin == pytest.approx(reference_gain_lin, rel=1e-5, abs=0)
    assert result.channel_loss_db == pytest.approx(reference_loss_db, rel=0, abs=1e-4)
    assert result.distance_m == pytest.approx(distance_m)
    assert dict(result.versions)["sionna-rt"] == "2.2.0"


def test_distance_and_frequency_scaling_and_repeatability():
    antenna = AntennaConfig("iso", "V", (0, 0, 0))
    def run(frequency_hz, distance_m):
        return radiolink_calc(frequency_hz, (0, 0, 0), (distance_m, 0, 0),
                              tx_antenna=antenna, rx_antenna=antenna, seed=42)
    base = run(3.5e9, 100)
    farther = run(3.5e9, 200)
    higher_frequency = run(7e9, 100)
    repeated = run(3.5e9, 100)
    assert farther.delay_s == pytest.approx(2 * base.delay_s, rel=1e-5, abs=1e-12)
    assert base.channel_gain_lin / farther.channel_gain_lin == pytest.approx(4, rel=1e-5)
    assert base.channel_gain_lin / higher_frequency.channel_gain_lin == pytest.approx(4, rel=1e-5)
    assert higher_frequency.delay_s == pytest.approx(base.delay_s, rel=1e-5, abs=1e-12)
    assert repeated.delay_s == pytest.approx(base.delay_s, rel=1e-5, abs=1e-12)
    assert repeated.channel_gain_lin == pytest.approx(base.channel_gain_lin, rel=1e-5, abs=0)


def test_example_consumes_result_without_paths_or_gui(capsys):
    example = Path(__file__).resolve().parents[1] / "learning skills" / "m01" / "run_m01.py"
    runpy.run_path(str(example), run_name="__main__")
    output = capsys.readouterr().out
    assert "d=100.0 m;" in output
    assert "d=200.0 m;" in output
    assert "loss=" in output
