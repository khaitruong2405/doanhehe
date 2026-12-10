import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
import unittest
import tempfile
from pathlib import Path
import numpy as np
from ung_dung.FCW.screen import gallery_paths, validate_points, rectify, save_points, load_points

class ScreenTest(unittest.TestCase):
    def test_rectify(self):
        im=np.zeros((240,320,3),np.uint8)
        im[40:200,50:270]=[70,120,180]
        p=[[50/319,40/239],[269/319,40/239],[269/319,199/239],[50/319,199/239]]
        result=rectify(im,p)
        self.assertEqual(result.shape,(240,320,3))
        self.assertTrue(np.all(result[10:-10,10:-10]==[70,120,180]))
    def test_vga_and_aspect(self):
        im=np.full((480,640,3),127,np.uint8)
        points=[[0,0],[1,0],[1,1],[0,1]]
        self.assertEqual(rectify(im,points,'4:3').shape,(480,640,3))
        wide=rectify(im,points,'16:9')
        self.assertEqual(wide.shape,(360,640,3))
        self.assertTrue(np.all(wide == 127))

    def test_invalid(self):
        for p in ([],[[0,0],[1,1],[1,0],[0,1]],[[0,0],[1,0],[1,.001],[0,.001]]):
            with self.assertRaises(ValueError):validate_points(p)
    def test_gallery_and_save(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ("B.JPG","a.png","x.txt"):(root/name).touch()
            self.assertEqual([p.name for p in gallery_paths(root)],["a.png","B.JPG"])
            p=[[0,0],[1,0],[1,1],[0,1]]
            config=root/"config.json"
            save_points(config,p)
            self.assertEqual(load_points(config),p)
            config.write_text("bad")
            self.assertIsNone(load_points(config))
