"""Compose the stationary Android application for verification and packaging."""
from argparse import ArgumentParser
from pathlib import Path

APP = Path(__file__).resolve().parent
BASE = APP.parents[2] / "core/physics/spatial"
NAMES = (
    "stationary_transport2d.axc", "stationary_geometry2d.axc",
    "stationary_step2d.axc", "stationary_grid2d.axc", "stationary_density2d.axc",
    "stationary_momentum2d.axc", "stationary_coupled2d.axc",
    "stationary_render2d.axc", "stationary_solid2d.axc", "stationary_adaptive2d.axc",
)

def source(build: int = 0) -> str:
    pressure = BASE / "stationary_pressure_graph.axc"
    parts = [
        f'use "{pressure}" (stationary_pressure_project_field, stationary_pressure_project_lattice, stationary_pressure_project_ticks, stationary_round_product)',
        *((BASE / name).read_text() for name in NAMES),
        (APP / "hud-font.axc").read_text(),
        (APP / "stationary_preview.axc").read_text(),
        f"sp_build() = {build}\n",
    ]
    return "\n".join(parts)

if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--build", type=int, default=0)
    args = parser.parse_args()
    args.output.write_text(source(args.build))
