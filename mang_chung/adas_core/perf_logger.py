"""Shared CSV performance and telemetry logger for LDW, FCW, and LKA tools."""
import csv
from datetime import datetime
from pathlib import Path
import threading
import time

try:
    import psutil
except ImportError:
    psutil = None



CSV_HEADERS = [
    "timestamp",
    "tool",
    "mode",
    "cpu_pct",
    "gpu_pct",
    "ram_mb",
    "vram_mb",
    "cam_fps",
    "proc_fps",
    "infer_ms",
    "frame_age_ms",
    "http_latency_ms",
    "cyd_resp_ms",
    "conn_state",
    "warn_state",
    "lka_trim_state",
]


def sample_system_metrics(use_cuda: bool = False) -> dict:
    """Sample CPU, RAM, GPU, and VRAM metrics safely without assuming hardware."""
    cpu_pct = 0.0
    ram_mb = 0.0
    if psutil is not None:
        cpu_pct = float(psutil.cpu_percent(interval=None))
        ram_mb = float(psutil.Process().memory_info().rss) / (1024.0 * 1024.0)

    gpu_pct = None
    vram_mb = None
    if use_cuda:
        try:
            import torch
            if torch.cuda.is_available():
                vram_mb = float(torch.cuda.memory_allocated(0)) / (1024.0 * 1024.0)
        except Exception:
            pass

    return {
        "cpu_pct": round(cpu_pct, 1),
        "gpu_pct": round(gpu_pct, 1) if gpu_pct is not None else "",
        "ram_mb": round(ram_mb, 1),
        "vram_mb": round(vram_mb, 1) if vram_mb is not None else "",
    }


class PerfCsvLogger:
    """Thread-safe CSV logger writing to data_chay/ket_qua/perf_<tool>_<date>.csv."""

    def __init__(self, tool_name: str, log_dir: Path | None = None):
        self.tool_name = tool_name
        root = Path(__file__).resolve().parents[2]
        self.log_dir = log_dir or (root / "data_chay" / "ket_qua")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = self.log_dir / f"perf_{tool_name.lower()}_{stamp}.csv"
        self._lock = threading.Lock()
        self._last_write = 0.0
        with self.path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_HEADERS)

    def log(
        self,
        *,
        mode: str = "real",
        cam_fps: float = 0.0,
        proc_fps: float = 0.0,
        infer_ms: float = 0.0,
        frame_age_ms: float = 0.0,
        http_latency_ms: float = 0.0,
        cyd_resp_ms: float = 0.0,
        conn_state: str = "DISCONNECTED",
        warn_state: str = "NONE",
        lka_trim_state: str = "OFF",
        use_cuda: bool = False,
        min_interval_s: float = 0.5,
    ) -> None:
        now = time.monotonic()
        if now - self._last_write < min_interval_s:
            return
        with self._lock:
            if now - self._last_write < min_interval_s:
                return
            self._last_write = now
            sys_m = sample_system_metrics(use_cuda=use_cuda)
            row = [
                datetime.now().isoformat(timespec="milliseconds"),
                self.tool_name,
                mode,
                sys_m["cpu_pct"],
                sys_m["gpu_pct"],
                sys_m["ram_mb"],
                sys_m["vram_mb"],
                round(cam_fps, 2),
                round(proc_fps, 2),
                round(infer_ms, 2) if infer_ms is not None else "",
                round(frame_age_ms, 1) if frame_age_ms is not None else "",
                round(http_latency_ms, 1) if http_latency_ms is not None else "",
                round(cyd_resp_ms, 1),
                conn_state,
                warn_state,
                lka_trim_state,
            ]
            with self.path.open("a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
