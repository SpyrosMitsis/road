"""Rebuild the decorative collision relief from the dashboard's STATS19 coordinates."""
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def draw_header():
    xy = ["location_easting_osgr", "location_northing_osgr"]
    source = ROOT / "data/dft-road-casualty-statistics-collision-last-5-years.csv"
    coords = pd.read_csv(source, usecols=xy)[xy].dropna().to_numpy() / 1000
    step = 3  # km per sample on the British National Grid
    density, _, _ = np.histogram2d(*coords.T, bins=[np.arange(0, 705, step), np.arange(0, 1305, step)])
    # Soften isolated grid edges without flattening the city peaks.
    padded = np.pad(density, 1)
    hills = np.sqrt((4*density + padded[:-2, 1:-1] + padded[2:, 1:-1]
                     + padded[1:-1, :-2] + padded[1:-1, 2:]) / 8) * 3.4
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-116 55 972 480">',
           '<g stroke-linejoin="round" stroke-linecap="round">']
    for row in reversed(range(hills.shape[1])):
        north = row * step
        base = 510 - north * .51
        height = hills[:, row]
        edges = np.flatnonzero(np.diff(np.r_[False, height > 0, False]))
        for start, end in edges.reshape(-1, 2):
            xs = np.arange(start, end) * step + 85 - north * .35
            ys = base - height[start:end]
            ridge = ' '.join(f'{x:.1f},{y:.1f}' for x, y in zip(xs, ys))
            svg.append(f'<path d="M{xs[0]-1.5:.1f},{base:.1f} L{ridge} '
                       f'L{xs[-1]+1.5:.1f},{base:.1f}Z" fill="#213e53" stroke="#88a8ba" stroke-width=".65"/>')
            # Warm highlights belong to the steepest parts of the surface, not named locations.
            for i in np.flatnonzero(np.minimum(height[start:end-1], height[start+1:end]) > 24):
                svg.append(f'<path d="M{xs[i]:.1f},{ys[i]:.1f}L{xs[i+1]:.1f},{ys[i+1]:.1f}" '
                           'fill="none" stroke="#edba79" stroke-width="1.25"/>')
    svg.append('</g></svg>')
    (ROOT / 'assets/atlas-relief.svg').write_text('\n'.join(svg), encoding='utf-8')


if __name__ == "__main__":
    draw_header()
