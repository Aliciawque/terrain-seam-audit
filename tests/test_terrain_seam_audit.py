import copy
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from terrain_seam_audit import InvalidInput, audit


ROOT = Path(__file__).resolve().parents[1]


def tile(apex):
    return {
        "positions": [[0, 0, 0], [0, 1, 0], [0, 2, 0], [apex, 1, 0]],
        "normals": [[0, 0, 1], [0, 1, 0]],
        "triangles": [[0, 1, 3], [1, 2, 3]],
        "normal_triangles": [[0, 0, 0], [0, 0, 0]],
        "boundary": [0, 1, 2],
    }


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.left, self.right = tile(-1), tile(1)

    def test_matches_through_face_winding_and_large_normal_scale(self):
        self.right["normals"][0] = [0, 0, 1.7e308]
        self.right["triangles"] = [[1, 0, 3], [2, 1, 3]]
        out = audit(self.left, self.right, 0, 0)
        self.assertTrue(out["pass"])
        self.assertEqual(out["endpoint_comparisons"], 4)

    def test_geometric_gap_without_normal_mismatch(self):
        self.right["positions"][1][0] = 0.02
        out = audit(self.left, self.right)
        self.assertEqual((out["position_failures"], out["normal_failures"]), (2, 0))
        self.assertAlmostEqual(out["max_gap"], 0.02)

    def test_split_corner_index_detects_one_jump_without_gap(self):
        self.right["triangles"][1] = [2, 1, 3]
        self.right["normal_triangles"][1] = [0, 1, 0]
        out = audit(self.left, self.right)
        self.assertEqual((out["position_failures"], out["normal_failures"]), (0, 1))
        rows = [x for x in out["endpoints"] if not x["normal_pass"]]
        self.assertEqual((rows[0]["edge"], rows[0]["endpoint"], rows[0]["right"]["normal_index"]),
                         (1, 0, 1))
        self.assertAlmostEqual(out["max_angle_deg"], 90)

    def test_oblique_and_opposite_normals(self):
        self.right["normals"][0] = [2, 0, 2]
        self.assertAlmostEqual(audit(self.left, self.right)["max_angle_deg"], 45)
        self.right["normals"][0] = [0, 0, -20]
        self.assertEqual(audit(self.left, self.right)["max_angle_deg"], 180)
        self.assertTrue(audit(self.left, self.right, 0, 180)["pass"])

    def test_explicit_reverse_not_nearest_vertex_guess(self):
        self.right["boundary"].reverse()
        self.assertFalse(audit(self.left, self.right)["pass"])
        self.assertTrue(audit(self.left, self.right, reverse_right=True)["pass"])

    def test_json_loose_limits_equal_pass(self):
        self.right["positions"][0][0] = 0.125
        self.right["normals"][0] = [0, 3, 0]
        self.assertTrue(audit(self.left, self.right, 0.125, 90)["pass"])

    def test_not_a_boundary_and_nonexistent_edge(self):
        for chain, faces in (([1, 3], 2), ([0, 2], 0)):
            with self.subTest(chain=chain):
                self.left["boundary"] = chain
                with self.assertRaisesRegex(InvalidInput, f"belongs to {faces} faces"):
                    audit(self.left, self.right)

    def test_unequal_boundaries_rejected(self):
        self.right["boundary"] = [0, 1]
        with self.assertRaisesRegex(InvalidInput, "same number"):
            audit(self.left, self.right)

    def test_malformed_indices_vectors_and_thresholds(self):
        errors = [("boundary", [0, 0]), ("triangles", [[0, 0, 3], [1, 2, 3]]),
                  ("normals", [[0, 0, 0], [0, 1, 0]]),
                  ("normal_triangles", [[True, 0, 0], [0, 0, 0]]),
                  ("normal_triangles", [[9, 0, 0], [0, 0, 0]]),
                  ("normal_triangles", [[0, 0, 0]]),
                  ("positions", [[math.inf, 0, 0], [0, 1, 0], [0, 2, 0], [-1, 1, 0]])]
        for key, value in errors:
            with self.subTest(key=key, value=value):
                left = copy.deepcopy(self.left)
                left[key] = value
                with self.assertRaises(InvalidInput):
                    audit(left, self.right)
        for gap, angle in ((-1, 5), (0, 181), (math.nan, 0)):
            with self.assertRaises(InvalidInput):
                audit(self.left, self.right, gap, angle)


class CLITests(unittest.TestCase):
    def run_cli(self, right, *flags):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "terrain_seam_audit.py"),
             str(ROOT / "examples" / "left.json"), str(right), *flags],
            capture_output=True, text=True, timeout=10,
        )

    def test_examples_pass_and_fail_independently(self):
        for filename, field in (("right-normal-jump.json", "normal_failures"),
                                ("right-gap.json", "position_failures")):
            with self.subTest(filename=filename):
                case = ROOT / "examples" / filename
                failed = self.run_cli(case, "--json")
                self.assertEqual(failed.returncode, 1, failed.stderr)
                data = json.loads(failed.stdout)
                self.assertTrue(data[field] > 0)
                opposite = {"normal_failures": "position_failures",
                            "position_failures": "normal_failures"}[field]
                self.assertEqual(data[opposite], 0)
                good = self.run_cli(case, "--max-gap", "0.03", "--max-angle", "91")
                self.assertEqual(good.returncode, 0, good.stderr)
                self.assertTrue(good.stdout.startswith("PASS:"))

    def test_invalid_inputs_do_not_emit_metrics(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.json"
            path.write_text('{"positions":[],"positions":[]}', encoding="utf-8")
            invalid = self.run_cli(path, "--json")
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, "")
        self.assertIn("duplicate JSON field", invalid.stderr)
