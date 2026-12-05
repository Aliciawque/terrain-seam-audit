# Terrain Seam Audit

Check a pair of terrain tiles after export or an LOD stitch, before opening a
renderer. Separate a **position gap** (a potential geometric crack) from a
**corner-normal jump** (a potential shading seam). One can fail independently
of the other.

Python 3.10 or newer, standard library only, no network or DCC required.

```sh
python3 terrain_seam_audit.py examples/left.json examples/right-normal-jump.json --json
python3 terrain_seam_audit.py examples/left.json examples/right-gap.json --json
python3 -m unittest discover -s tests -v
```

With default thresholds, the first example reports a 90° jump on only one
corner and no position gap; the second reports a 0.02-unit position gap and
zero normal angle. Both intentionally exit 1. Pass `--max-angle 90` on the
first, or `--max-gap 0.02` on the second, to see the inclusive threshold pass.

## Input: two JSON files

Each file uses exactly these fields (all indices zero-based):

```json
{
  "positions": [[0, 0, 0], [0, 1, 0], [-1, 0, 0]],
  "normals": [[0, 0, 1], [0, 1, 1]],
  "triangles": [[0, 1, 2]],
  "normal_triangles": [[0, 1, 0]],
  "boundary": [0, 1]
}
```

- `positions`: XYZ triples, in a **shared** coordinate system and units.
- `normals`: nonzero XYZ direction triples, transformed into that same frame.
  The tool normalizes them; their lengths do not affect the result.
- `triangles`: position indices, one triple per triangle.
- `normal_triangles`: separate normal indices, one triple per triangle in the
  same corner order. Convert point normals to one index per point if normals
  are not split. For a split corner, use the actual normal reference of its
  triangle, not an averaged vertex normal.
- `boundary`: an open edge chain of distinct position indices. Consecutive
  indices must form an actual edge owned by exactly one triangle of that tile.

For a Houdini export, triangulate first; emit each triangle's point numbers
and the corresponding corner `N` references. Order the seam points along each
side from the same endpoint. Adjacent entries in the two arrays are assumed
to correspond; there is no nearest-neighbor search. Use `--reverse-right` if
the right chain was exported in the opposite order. A shared interior chain
vertex is measured once for each adjacent seam edge, intentionally: different
triangles can refer to different normals at the same position.

## Limits and reports

`--max-gap` sets the Euclidean distance allowance in input units (default
0.001); `--max-angle` sets the normal angle in degrees (default 5, range 0–180).
Thresholds are inclusive. Mesh indices and normal vectors are validated before
comparison. `--json` includes metrics and pass flags per endpoint, plus input
position, normal and triangle indices to locate problems. Summary counts are
**endpoint comparisons**, not unique vertices.

Exit **0** means both metrics meet their thresholds; **1** means at least one
threshold failed; **2** means invalid or unreadable input. Invalid inputs
produce a diagnostic on stderr and no partial JSON report. Input is bounded to
16 MiB per tile.

This is a narrow offline regression check, not a stitcher, renderer, or full mesh
validator. It does not find seam correspondences, convert transforms, repair
geometry, detect or resolve T-junctions, check triangle area or the entire surface,
or support unequal chain lengths. For unequal LOD boundaries, first export
matching endpoints from the stitch or use a topology-aware diagnostic instead.
Texture, lighting, displacements and runtime LOD selection are outside scope.
