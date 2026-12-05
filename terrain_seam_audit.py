#!/usr/bin/env python3
"""Measure position gaps and corner-normal jumps along two indexed terrain edges."""

import argparse
import json
import math
import sys
from pathlib import Path


MAX_INPUT = 16 * 1024 * 1024
FIELDS = {"positions", "normals", "triangles", "normal_triangles", "boundary"}


class InvalidInput(ValueError):
    pass


def object_from_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidInput(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def invalid_constant(token):
    raise InvalidInput(f"not a finite JSON number: {token}")


def read_mesh(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise InvalidInput("mesh JSON exceeds 16 MiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=object_from_pairs,
                      parse_constant=invalid_constant)


def finite(value, label):
    if type(value) not in (float, int):
        raise InvalidInput(f"{label} must be a finite number")
    try:
        value = float(value)
    except OverflowError as exc:
        raise InvalidInput(f"{label} is outside floating-point range") from exc
    if not math.isfinite(value):
        raise InvalidInput(f"{label} must be a finite number")
    return value


def arr(value, label, minimum, exact=None):
    if not isinstance(value, list) or len(value) < minimum:
        raise InvalidInput(f"{label} must be an array with at least {minimum} items")
    if exact is not None and len(value) != exact:
        raise InvalidInput(f"{label} must have {exact} items")
    return value


def indices(values, size, label):
    for index in values:
        if type(index) is not int or not 0 <= index < size:
            raise InvalidInput(f"{label}: index {index!r} outside [0, {size})")
    return tuple(values)


def vectors(values, label):
    return [tuple(finite(v, f"{label}[{i}]")
                  for v in arr(row, f"{label}[{i}]", 3, 3))
            for i, row in enumerate(arr(values, label, 1))]


def unit(vector, label):
    scale = max(map(abs, vector))
    if scale == 0:
        raise InvalidInput(f"{label} must not be a zero normal")
    scaled = tuple(v / scale for v in vector)
    length = math.hypot(*scaled)
    return tuple(v / length for v in scaled)


def angle_deg(a, b):
    x, y, z = a
    i, j, k = b
    cross = (y*k-z*j, z*i-x*k, x*j-y*i)
    return math.degrees(math.atan2(math.hypot(*cross), x*i + y*j + z*k))


def edge_key(a, b):
    return (a, b) if a < b else (b, a)


def seam(mesh, side, reverse=False):
    if not isinstance(mesh, dict) or set(mesh) != FIELDS:
        raise InvalidInput(f"{side} requires exactly the fields {', '.join(sorted(FIELDS))}")
    pos = vectors(mesh["positions"], f"{side}.positions")
    normals = [unit(v, f"{side}.normals[{i}]")
               for i, v in enumerate(vectors(mesh["normals"], f"{side}.normals"))]
    triangles = arr(mesh["triangles"], f"{side}.triangles", 1)
    normal_triangles = arr(mesh["normal_triangles"], f"{side}.normal_triangles", 1,
                           len(triangles))
    boundary = indices(arr(mesh["boundary"], f"{side}.boundary", 2),
                       len(pos), f"{side}.boundary")
    if len(set(boundary)) != len(boundary):
        raise InvalidInput(f"{side}.boundary must be an open chain of distinct indices")
    if reverse:
        boundary = boundary[::-1]
    pairs = list(zip(boundary, boundary[1:]))
    requested = {edge_key(a, b): [] for a, b in pairs}
    for i, (face, ns) in enumerate(zip(triangles, normal_triangles)):
        label = f"{side}.triangles[{i}]"
        face = indices(arr(face, label, 3, 3), len(pos), label)
        label = f"{side}.normal_triangles[{i}]"
        ns = indices(arr(ns, label, 3, 3), len(normals), label)
        if len(set(face)) != 3:
            raise InvalidInput(f"{side}.triangles[{i}] repeats a position index")
        for a, b in ((0, 1), (1, 2), (2, 0)):
            key = edge_key(face[a], face[b])
            if key in requested:
                requested[key].append({face[a]: (ns[a], i), face[b]: (ns[b], i)})

    result = []
    for a, b in pairs:
        owners = requested[edge_key(a, b)]
        if len(owners) != 1:
            raise InvalidInput(f"{side} edge {a}-{b} belongs to {len(owners)} faces; expected 1")
        if pos[a] == pos[b]:
            raise InvalidInput(f"{side} edge {a}-{b} has zero length")
        owner = owners[0]
        result.append(tuple((p, pos[p], owner[p][0], normals[owner[p][0]], owner[p][1])
                            for p in (a, b)))
    return result


def threshold(gap, angle):
    gap, angle = finite(gap, "max position gap"), finite(angle, "max normal angle")
    if gap < 0 or not 0 <= angle <= 180:
        raise InvalidInput("gap limit must be nonnegative; angle limit must be in [0, 180]")
    return gap, angle


def audit(left, right, max_gap=0.001, max_angle_deg=5.0, reverse_right=False):
    max_gap, max_angle_deg = threshold(max_gap, max_angle_deg)
    left_seam = seam(left, "left")
    right_seam = seam(right, "right", reverse=reverse_right)
    if len(left_seam) != len(right_seam):
        raise InvalidInput("boundary chains need the same number of corresponding endpoints")

    rows = []
    for edge, (l, r) in enumerate(zip(left_seam, right_seam)):
        for end, (a, b) in enumerate(zip(l, r)):
            p, xyz, ni, nv, f = a
            p2, xyz2, ni2, nv2, f2 = b
            gap = math.dist(xyz, xyz2)
            if not math.isfinite(gap):
                raise InvalidInput("position gap is outside floating-point range")
            jump = angle_deg(nv, nv2)
            rows.append({
                "edge": edge, "endpoint": end,
                "left": {"position_index": p, "normal_index": ni, "triangle_index": f},
                "right": {"position_index": p2, "normal_index": ni2, "triangle_index": f2},
                "gap": gap, "angle_deg": jump,
                "position_pass": gap <= max_gap, "normal_pass": jump <= max_angle_deg,
            })
    gap_failures = sum(not x["position_pass"] for x in rows)
    normal_failures = sum(not x["normal_pass"] for x in rows)
    return {
        "pass": not (gap_failures or normal_failures),
        "edge_pairs": len(left_seam), "endpoint_comparisons": len(rows),
        "position_failures": gap_failures, "normal_failures": normal_failures,
        "max_gap": max(x["gap"] for x in rows),
        "max_angle_deg": max(x["angle_deg"] for x in rows),
        "limits": {"gap": max_gap, "angle_deg": max_angle_deg},
        "endpoints": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--max-gap", type=float, default=0.001,
                        help="maximum endpoint distance in input units (default 0.001)")
    parser.add_argument("--max-angle", type=float, default=5.0,
                        help="maximum corner-normal angle in degrees (default 5)")
    parser.add_argument("--reverse-right", action="store_true",
                        help="reverse the right chain before comparison")
    parser.add_argument("--json", action="store_true", help="print machine-readable report")
    args = parser.parse_args(argv)
    try:
        result = audit(read_mesh(args.left), read_mesh(args.right), args.max_gap,
                       args.max_angle, args.reverse_right)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
    else:
        print(f"{'PASS' if result['pass'] else 'FAIL'}: {result['edge_pairs']} edge pair(s)")
        print(f"Position: max {result['max_gap']:.9g} input units, "
              f"{result['position_failures']} failures")
        print(f"Normals: max {result['max_angle_deg']:.9g} degrees, "
              f"{result['normal_failures']} failures")
        for row in result["endpoints"]:
            if not (row["position_pass"] and row["normal_pass"]):
                print(f"  Edge {row['edge']} endpoint {row['endpoint']}: "
                      f"gap={row['gap']:.9g}, angle={row['angle_deg']:.9g}")
    return int(not result["pass"])


if __name__ == "__main__":
    raise SystemExit(main())
