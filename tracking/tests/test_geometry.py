from django.test import SimpleTestCase

from core.testing import INSIDE, NAIROBI_BOX, OUTSIDE
from tracking.geometry import BoundaryError, covers, extract_boundary


class GeometryTests(SimpleTestCase):
    def setUp(self):
        self.fence = extract_boundary(NAIROBI_BOX)

    def test_inside_outside_and_edge(self):
        self.assertTrue(covers(self.fence, *INSIDE))
        self.assertFalse(covers(self.fence, *OUTSIDE))
        self.assertTrue(covers(self.fence, -1.45, 36.8))  # on the southern edge counts as inside

    def test_holes_are_outside(self):
        donut = extract_boundary({
            "type": "Polygon",
            "coordinates": [
                [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
                [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
            ],
        })
        self.assertTrue(covers(donut, 2, 2))
        self.assertFalse(covers(donut, 5, 5))

    def test_feature_collection_becomes_multipolygon(self):
        fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": NAIROBI_BOX}]}
        self.assertEqual(extract_boundary(fc)["type"], "MultiPolygon")

    def test_rejects_non_polygons_and_bad_shapes(self):
        with self.assertRaises(BoundaryError):
            extract_boundary({"type": "Point", "coordinates": [36.8, -1.29]})
        with self.assertRaises(BoundaryError):  # self-intersecting bow tie
            extract_boundary({"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]})
        with self.assertRaises(BoundaryError):  # too few points
            extract_boundary({"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0]]]})
        with self.assertRaises(BoundaryError):  # out of range
            extract_boundary({"type": "Polygon", "coordinates": [[[0, 0], [200, 0], [200, 1], [0, 0]]]})
        with self.assertRaises(BoundaryError):
            extract_boundary("not json")

    def test_ring_is_closed_automatically(self):
        b = extract_boundary({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]})
        ring = b["coordinates"][0][0]
        self.assertEqual(ring[0], ring[-1])
