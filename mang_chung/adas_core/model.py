from adas_core.paths import LDW_CONFIG, MODEL_RUNS, REFERENCE_MODEL
from .client import ROOT

CONFIG = LDW_CONFIG
RUNS = MODEL_RUNS
REFERENCE = REFERENCE_MODEL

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


