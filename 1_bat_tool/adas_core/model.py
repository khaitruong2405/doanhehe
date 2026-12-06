from .client import ROOT

CONFIG = ROOT / "1_bat_tool" / "cau_hinh"
RUNS = CONFIG.parent.parent / 'data_chay' / 'yolo_dataset' / 'runs'
REFERENCE = CONFIG.parent / 'hieu_chinh_va_day_lai' / 'yolo' / 'Model' / 'autonomous_vehicle.pt'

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


