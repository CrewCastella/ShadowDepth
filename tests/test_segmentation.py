import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shadowdepth"))
from segmentation import add_parts, choose_mask, clean_mask, lasso_mask, point_grid, trim_tails


def rect(x0, y0, x1, y1):
    mask = np.zeros((100, 100), dtype=bool)
    mask[y0:y1, x0:x1] = True
    return mask


class SegmentSelectionTests(unittest.TestCase):
    def setUp(self):
        self.inv = np.ones((100, 100), dtype=np.float32)
        self.lasso = rect(20, 20, 80, 80)

    def test_lasso_fills_the_drawn_loop(self):
        result = lasso_mask([(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)], (101, 51))
        self.assertTrue(result[25, 50])
        self.assertFalse(result[5, 50])
        self.assertFalse(result[25, 5])

    def test_lead_in_line_does_not_stretch_the_loop(self):
        tail = rect(2, 60, 20, 62)  # a 100 px test image trims slivers up to 2 px wide
        result = trim_tails(self.lasso | tail)
        self.assertFalse(result[:, :19].any())  # only the pixel touching the loop may remain
        self.assertTrue(result[50, 50])
        thin = rect(10, 50, 90, 52)  # a loop around something thin must survive
        np.testing.assert_array_equal(trim_tails(thin), thin)

    def test_whole_subject_beats_a_more_confident_part(self):
        part, whole = rect(40, 30, 60, 45), rect(28, 27, 72, 74)
        result = choose_mask([part, whole], [0.97, 0.85], self.inv, self.lasso)
        np.testing.assert_array_equal(result, whole)

    def test_subject_beats_everything_inside_the_loop(self):
        filled, subject = self.lasso.copy(), rect(25, 25, 75, 75)
        result = choose_mask([filled, subject], [0.92, 0.90], self.inv, self.lasso)
        np.testing.assert_array_equal(result, subject)

    def test_result_stays_inside_the_loop(self):
        result = choose_mask([rect(25, 25, 95, 75)], [0.9], self.inv, self.lasso)
        self.assertTrue(result[50, 50])
        self.assertFalse(result[:, 83:].any())

    def test_specks_are_removed_but_large_pieces_stay(self):
        pieces = rect(25, 25, 45, 75) | rect(55, 25, 75, 75)
        np.testing.assert_array_equal(clean_mask(pieces | rect(50, 22, 52, 24)), pieces)

    def test_pinholes_are_filled_but_large_gaps_stay(self):
        subject = rect(25, 25, 75, 75) & ~rect(55, 40, 70, 60)
        np.testing.assert_array_equal(clean_mask(subject & ~rect(35, 35, 38, 38)), subject)

    def test_points_are_spread_inside_the_loop(self):
        points = point_grid(self.lasso)
        self.assertTrue(30 <= len(points) <= 80, len(points))
        self.assertTrue(all(self.lasso[int(y), int(x)] for x, y in points))
        xs, ys = zip(*points)
        self.assertTrue(min(xs) < 30 and max(xs) > 70 and min(ys) < 30 and max(ys) > 70)
        self.assertEqual(point_grid(rect(0, 0, 0, 0)), [])

    def test_parts_inside_the_loop_are_added(self):
        face, hair, clothes = rect(40, 35, 60, 50), rect(35, 25, 65, 35), rect(30, 50, 85, 75)
        result = add_parts(face, [(hair, 0.9, 0.9), (clothes, 0.8, 0.8)], self.inv, self.lasso)
        self.assertTrue(result[30, 50] and result[60, 50] and result[40, 50])
        self.assertFalse(result[:, 83:].any())  # the part that sticks out is cut at the line

    def test_parts_that_do_not_belong_are_left_out(self):
        face, part = rect(40, 35, 60, 50), rect(30, 55, 50, 70)
        rim = self.lasso & ~rect(23, 23, 77, 77)
        cases = {"unsure": (part, 0.5, 0.9), "unstable": (part, 0.9, 0.5), "speck": (rect(30, 60, 33, 63), 0.9, 0.9),
                 "a quarter outside": (rect(60, 55, 87, 70), 0.9, 0.9),
                 "along the line": (rim, 0.9, 0.9)}
        for name, case in cases.items():
            with self.subTest(name):
                np.testing.assert_array_equal(add_parts(face, [case], self.inv, self.lasso), face)

    def test_parts_far_behind_the_subject_are_left_out(self):
        face, behind, near = rect(40, 35, 60, 50), rect(25, 55, 45, 70), rect(55, 55, 75, 70)
        inv = np.ones((100, 100), dtype=np.float32)
        inv[55:70, 25:45] = 0.5   # twice as far as the face
        inv[55:70, 55:75] = 2.0   # nearer than the face, such as a raised hand
        result = add_parts(face, [(behind, 0.9, 0.9), (near, 0.9, 0.9)], inv, self.lasso)
        np.testing.assert_array_equal(result, face | near)

    def test_candidate_outside_the_loop_is_rejected(self):
        for mask in (np.ones((100, 100), dtype=bool), rect(0, 0, 10, 10), rect(0, 0, 0, 0)):
            with self.subTest(area=int(mask.sum())), self.assertRaises(ValueError):
                choose_mask([mask], [0.9], self.inv, self.lasso)

    def test_empty_loop(self):
        with self.assertRaises(ValueError):
            choose_mask([self.lasso], [0.9], self.inv, rect(0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
