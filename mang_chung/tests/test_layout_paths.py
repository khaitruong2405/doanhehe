"""Regression checks for package relocation and cwd-independent resources."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
for base in (ROOT,ROOT/'mang_chung',ROOT/'1_bat_tool'):
    sys.path.insert(0,str(base))
import importlib,os,subprocess,tempfile,unittest
from adas_core import paths

class LayoutPathsTest(unittest.TestCase):
    def test_foreground_modules_resolve_inside_new_app_tree(self):
        import tool_launcher
        for kind,name in tool_launcher.MODULES.items():
            module=importlib.import_module(name)
            self.assertEqual(Path(module.__file__).resolve().parent,paths.APPS/kind)

    def test_paths_and_imports_from_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as cwd:
            env=os.environ.copy()
            env['PYTHONPATH']=os.pathsep.join(map(str,(ROOT,ROOT/'mang_chung',ROOT/'1_bat_tool')))
            code=('import importlib; from pathlib import Path; from adas_core import paths; '
                  'import tool_launcher; [importlib.import_module(m) for m in tool_launcher.MODULES.values()]; '
                  'assert paths.FCW_MODEL.is_file(); assert paths.MURTAZA.is_file(); '
                  'assert paths.ROOT == Path('+repr(str(ROOT))+'); '
                  'import tools.discover_devices; print("cwd-independent imports OK")')
            result=subprocess.run([sys.executable,'-B','-c',code],cwd=cwd,env=env,text=True,capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_direct_script_import_bootstraps_without_pythonpath(self):
        with tempfile.TemporaryDirectory() as cwd:
            for kind in ('LDW','FCW','LKA'):
                path=ROOT/'ung_dung'/kind/'main.py'
                code='import runpy; data=runpy.run_path('+repr(str(path))+', run_name="layout_import_only"); assert data["__package__"] == '+repr('ung_dung.')+'+'+repr(kind)
                result=subprocess.run([sys.executable,'-I','-B','-c',code],cwd=cwd,text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,0,kind+result.stdout+result.stderr)

    def test_per_tool_calibration_and_shared_resources(self):
        self.assertNotEqual(paths.LDW_CONFIG,paths.LKA_CONFIG)
        self.assertTrue((paths.LDW_CONFIG/'cau_hinh_vung_quan_sat.json').is_file())
        self.assertTrue((paths.LKA_CONFIG/'cau_hinh_bev_cm.json').is_file())
        self.assertTrue(paths.REFERENCE_MODEL.is_file())
        self.assertTrue(paths.FCW_MODEL.is_file())
        self.assertTrue(paths.SAMPLES.is_dir())
        self.assertTrue((paths.SHARED/'hieu_chinh_va_day_lai'/'bieu_tuong').is_dir())

if __name__=='__main__':unittest.main()
