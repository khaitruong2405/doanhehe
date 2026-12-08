from .client import ROOT

CONFIG = ROOT / "data_chay" / "cau_hinh" / "tool"
RUNS = ROOT / 'data_chay' / 'yolo_dataset' / 'runs'
REFERENCE = ROOT / 'data_chay' / 'mo_hinh' / 'autonomous_vehicle.pt'

def current_model():
    try:
        relative = (RUNS / 'active_model.txt').read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError):
        return REFERENCE
    try:
        best = (RUNS / relative).resolve()
    except (OSError, RuntimeError, ValueError):
        return REFERENCE
    if best.is_relative_to(RUNS.resolve()) and best.name == 'best.pt' and best.is_file():
        return best
    return REFERENCE


