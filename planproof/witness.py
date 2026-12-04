"""Witness 2: re-derive the plan's facts from the rendered PIXELS.

Nothing here reads the scene graph's walls, doors or areas. It only uses:
  * the clean rendered image,
  * the rendering constants (px per metre, wall thickness, origin), and
  * one seed point per room (to attach a name to each detected region;
    room names live in text, and we deliberately avoid OCR so the witness
    stays deterministic).

Method
  1. wall mask   = pure-black pixels
  2. close door gaps with horizontal and vertical line kernels longer than a
     door; the pixels the closing ADDS are door-opening candidates
  3. label the remaining free space: one region per room + the outside
  4. a door is an added component that touches exactly two regions
  5. room area (centre-line) from region pixels:
        A_c = A_in + P_in * t/2 + 4 * (t/2)^2      (exact for rectilinear rooms)
  6. centroids from region pixels
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .geometry import DOOR_W, OUTSIDE


@dataclass
class PixelView:
    """The plan as seen from pixels. Mirrors the interface of TruthView."""
    names: dict[int, str]
    areas: dict[int, float]
    centroids: dict[int, tuple[float, float]]
    doors: list[tuple[int, int]]
    n_regions: int
    compass_rot: int
    stated_total: float
    problems: list[str] = field(default_factory=list)


def pixel_witness(img: np.ndarray, meta: dict, names: dict[int, str],
                  compass_rot: int, stated_total: float) -> PixelView:
    s = meta["px_per_m"]
    t = meta["wall_px"]
    ox, oy = meta["origin"]
    problems: list[str] = []

    wall = (img < 20).all(axis=2)
    k = int(round(DOOR_W * s * 1.6))          # longer than the widest opening (entrance = 1.0 m)
    closed = wall | ndimage.binary_closing(wall, structure=np.ones((1, k), bool)) \
                  | ndimage.binary_closing(wall, structure=np.ones((k, 1), bool))

    free = ~closed
    regions, n_lab = ndimage.label(free)       # 4-connectivity
    outside = regions[0, 0]

    # attach names to regions via the seed points
    rid_of_region: dict[int, int] = {}
    for rid, (sx, sy) in meta["seeds"].items():
        lab = int(regions[sy, sx])
        if lab == 0 or lab == outside:
            problems.append(f"seed_not_in_room:{rid}")
            continue
        if lab in rid_of_region:
            problems.append(f"two_rooms_one_region:{rid_of_region[lab]},{rid}")
            continue
        rid_of_region[lab] = rid

    # independent room count: every enclosed free region bigger than 1 m^2
    sizes = ndimage.sum_labels(np.ones_like(regions), regions, index=np.arange(n_lab + 1))
    big = [lab for lab in range(1, n_lab + 1) if lab != outside and sizes[lab] >= s * s]
    n_regions = len(big)

    areas: dict[int, float] = {}
    centroids: dict[int, tuple[float, float]] = {}
    for lab, rid in rid_of_region.items():
        m = regions == lab
        a_in = float(m.sum())
        perim = float(np.count_nonzero(m[:, 1:] != m[:, :-1]) + np.count_nonzero(m[1:, :] != m[:-1, :]))
        a_c = a_in + perim * t / 2 + 4 * (t / 2) ** 2
        areas[rid] = a_c / (s * s)
        ys, xs = np.nonzero(m)
        # centre of the region's bounding box == room centre for rectangles,
        # but use the pixel mean so non-rectangular regions are handled too
        centroids[rid] = ((xs.mean() - ox + 0.5) / s, (ys.mean() - oy + 0.5) / s)

    # door openings = pixels added by the closing that bridge two regions
    added = closed & ~wall
    comps, n_comp = ndimage.label(added, structure=np.ones((3, 3), bool))
    doors: list[tuple[int, int]] = []
    objs = ndimage.find_objects(comps)
    for ci, sl in enumerate(objs, 1):
        if sl is None:
            continue
        # look at a padded window around the component
        y0, y1 = max(sl[0].start - 3, 0), min(sl[0].stop + 3, img.shape[0])
        x0, x1 = max(sl[1].start - 3, 0), min(sl[1].stop + 3, img.shape[1])
        cm = comps[y0:y1, x0:x1] == ci
        ring = ndimage.binary_dilation(cm, iterations=2) & ~cm
        touched = set(np.unique(regions[y0:y1, x0:x1][ring]).tolist()) - {0}
        touched = {lab for lab in touched if lab == outside or lab in rid_of_region}
        if len(touched) < 2:
            continue                          # window slivers, scale bar bridges, etc.
        if len(touched) > 2:
            problems.append(f"door_touches_{len(touched)}_regions")
            continue
        a, b = sorted(touched)
        ra = OUTSIDE if a == outside else rid_of_region[a]
        rb = OUTSIDE if b == outside else rid_of_region[b]
        doors.append(tuple(sorted((ra, rb), key=lambda v: (v == OUTSIDE, v))))

    return PixelView(
        names=names, areas=areas, centroids=centroids, doors=doors,
        n_regions=n_regions, compass_rot=compass_rot, stated_total=stated_total,
        problems=problems,
    )
