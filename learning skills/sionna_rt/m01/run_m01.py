"""Consume M01 numerical results without GUI, Paths or a file schema."""

from drone_sim.propagation.free_space import AntennaConfig, radiolink_calc


def main():
    antenna = AntennaConfig(pattern="dipole", polarization="V", orientation_rad=(0, 0, 0))
    for rx_pos_m in ((100, 0, 0), (200, 0, 0)):
        result = radiolink_calc(
            frequency_hz=3.5e9, tx_pos_m=(0, 0, 0), rx_pos_m=rx_pos_m,
            tx_antenna=antenna, rx_antenna=antenna, seed=42,
        )
        if not result.has_los_path:
            print(f"RX={rx_pos_m}: valid LoS path not found")
            continue
        loss = "no finite loss (zero response)" if result.channel_loss_db is None else f"{result.channel_loss_db:.6f} dB"
        print(f"d={result.distance_m:.1f} m; delay={result.delay_s * 1e9:.6f} ns; "
              f"gain={result.channel_gain_lin:.9e}; loss={loss}")
        print(f"backend={result.backend_variant}; versions={dict(result.versions)}")


if __name__ == "__main__":
    main()
