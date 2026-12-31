import unittest
import numpy as np
from duel import simulate_pair,capture_angle,capture_rc
from ellipsoid import fit
from mag_page import heading

class TestDuel(unittest.TestCase):
    def test_equal_initial_and_zero_gain(self):
        for angle in [-25,25]:
            a,b=simulate_pair([0.]*1001,angle,[(9,1.5,3),(0,0,0)],0)
            self.assertEqual(a.angles[0],angle)
            self.assertEqual(b.angles,[angle]*1001)
            self.assertIsNone(b.settled)
            self.assertAlmostEqual(a.peak,1.7977,places=3)
            self.assertIsNotNone(a.settled)

    def test_no_stale_capture(self):
        r={'streams':{'attitude':[[1,0,20,0]]},'times':[0,4],'rows':[[1500,1500]]*2,'params':{}}
        self.assertRaises(ValueError,capture_angle,r,1.6,1)
        self.assertRaises(ValueError,capture_rc,r,4,0)
        self.assertRaises(ValueError,capture_angle,r,1,0)

    def test_known_ellipsoid(self):
        rng=np.random.default_rng(43)
        unit=rng.normal(size=(2200,3))
        unit/=np.linalg.norm(unit,axis=1)[:,None]
        points=unit@np.array([[540,20,0],[20,370,-30],[0,-30,490]])+[30,-40,50]
        f=fit(points)
        np.testing.assert_allclose(f.offset,[30,-40,50],atol=1e-6)
        np.testing.assert_allclose(f.apply(points),unit,atol=1e-6)
        self.assertRaises(ValueError,fit,points[:40])
        self.assertRaises(ValueError,fit,np.ones((300,3)))
        self.assertRaises(ValueError,fit,points[unit[:,2]>.3])
        points[:,2]=0
        self.assertRaises(ValueError,fit,points)
        self.assertEqual(heading([0,-1,0],[0,0]),90)
        self.assertIsNone(heading([0,0,1],[0,0]))
