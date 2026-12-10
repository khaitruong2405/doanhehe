"""Single foreground Tool per Windows laptop; no background core service."""
from pathlib import Path
import sys
for _base in (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[1] / "mang_chung"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
from adas_core.paths import RUNTIME
import importlib
import os

MODULES = {"LDW": "ung_dung.LDW.main", "FCW": "ung_dung.FCW.main", "LKA": "ung_dung.LKA.main"}

def main():
    import msvcrt
    if len(sys.argv) != 2 or sys.argv[1] not in MODULES:
        raise SystemExit("Choose LDW, FCW or LKA")
    kind=sys.argv[1]
    os.environ["ADAS_CAMERA_PROFILE"] = kind
    run=RUNTIME
    run.mkdir(parents=True,exist_ok=True)
    with (run/"exclusive_tool.lock").open("a+b") as lock:
        if lock.tell()==0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            raise SystemExit("Close the active LDW/FCW/LKA Tool first.")
        # Keep lock until OS process exit, including daemon workers.
        code = 0
        try:
            importlib.import_module(MODULES[kind]).main()
        except BaseException:
            import traceback
            traceback.print_exc()
            code = 1
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)  # UI close callbacks must complete first; OS releases CPU/GPU/lock

if __name__=="__main__":
    main()
