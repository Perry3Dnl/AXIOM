"""Compose the stationary Android application for both verification and packaging."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'core/physics/spatial'
NAMES=('stationary_transport2d.axc','stationary_geometry2d.axc','stationary_step2d.axc','stationary_grid2d.axc','stationary_density2d.axc','stationary_momentum2d.axc','stationary_coupled2d.axc','stationary_render2d.axc','stationary_solid2d.axc')
def source():
    return 'use "'+str(BASE/'stationary_pressure_graph.axc')+'" (stationary_pressure_project_field, stationary_pressure_project_precise, stationary_round_product)\n'+'\n'.join((BASE/name).read_text() for name in NAMES)+'\n'+(Path(__file__).parent/'stationary_preview.axc').read_text()
if __name__=='__main__':
    Path(sys.argv[1]).write_text(source())
