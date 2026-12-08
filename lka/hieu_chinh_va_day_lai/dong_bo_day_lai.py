"""Đồng bộ dữ liệu ghi dạy lái (frames.jsonl + cyd_status.jsonl) thành dataset sạch.

Chỉ xử lý offline trên thư mục phiên đã ghi bởi GhiDuLieu; không kết nối phần cứng/động cơ.
"""
import argparse
import bisect
import json
from pathlib import Path


def _load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _extract_cmd(status: dict) -> tuple | None:
    if not isinstance(status, dict):
        return None
    if not status.get("command_valid", False):
        return None
    if status.get("motion_state") == "STOP":
        return None
    return (
        status.get("steering_effective"),
        status.get("throttle_cmd"),
        status.get("manual_left"),
        status.get("manual_right"),
        status.get("control_mode"),
    )


def sync_session(session_dir: str | Path, max_gap_s: float = 0.5) -> dict:
    """Đồng bộ frames.jsonl và cyd_status.jsonl theo timestamp monotonic.

    Mỗi frame chỉ được giữ lại nếu có 2 mẫu CYD kẹp trước/sau trong khoảng max_gap_s
    và cả hai mẫu đều hợp lệ, không STOP, và có cùng lệnh điều khiển.
    """
    folder = Path(session_dir)
    frames = _load_jsonl(folder / "frames.jsonl")
    cyd_rows = _load_jsonl(folder / "cyd_status.jsonl")

    valid_polls = []
    for row in cyd_rows:
        status = row.get("status")
        t_poll = row.get("receive_s")
        if status is None or t_poll is None:
            continue
        valid_polls.append((float(t_poll), status))
    valid_polls.sort(key=lambda x: x[0])
    poll_times = [p[0] for p in valid_polls]

    synced = []
    reasons = {
        "no_bracketing_poll": 0,
        "gap_too_large": 0,
        "invalid_or_stop": 0,
        "command_mismatch": 0,
    }

    for fr in frames:
        t_frame = fr.get("monotonic_receive_s")
        if t_frame is None:
            reasons["no_bracketing_poll"] += 1
            continue
        t_frame = float(t_frame)
        idx = bisect.bisect_right(poll_times, t_frame)
        if idx == 0 or idx >= len(poll_times):
            reasons["no_bracketing_poll"] += 1
            continue

        t_prev, s_prev = valid_polls[idx - 1]
        t_next, s_next = valid_polls[idx]
        if (t_next - t_prev) > max_gap_s:
            reasons["gap_too_large"] += 1
            continue

        cmd_prev = _extract_cmd(s_prev)
        cmd_next = _extract_cmd(s_next)
        if cmd_prev is None or cmd_next is None:
            reasons["invalid_or_stop"] += 1
            continue
        if cmd_prev != cmd_next:
            reasons["command_mismatch"] += 1
            continue

        synced.append({
            "index": fr.get("index"),
            "image": fr.get("image"),
            "t_receive_s": fr.get("t_receive_s"),
            "monotonic_receive_s": t_frame,
            "steering_effective": cmd_prev[0],
            "throttle_cmd": cmd_prev[1],
            "manual_left": cmd_prev[2],
            "manual_right": cmd_prev[3],
            "control_mode": cmd_prev[4],
        })

    out_jsonl = folder / "synced_day_lai.jsonl"
    with out_jsonl.open("w", encoding="utf-8") as f:
        for item in synced:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    summary = {
        "total_frames": len(frames),
        "total_cyd_polls": len(cyd_rows),
        "valid_cyd_polls": len(valid_polls),
        "synced_frames": len(synced),
        "dropped_reasons": reasons,
        "output_file": str(out_jsonl),
    }
    (folder / "sync_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Đồng bộ dữ liệu dạy lái (frames.jsonl + cyd_status.jsonl)."
    )
    parser.add_argument("session_dir", help="Thư mục phiên ghi bởi GhiDuLieu")
    parser.add_argument("--max-gap", type=float, default=0.5, help="Khoảng cách tối đa (s) giữa 2 poll CYD")
    args = parser.parse_args()
    summary = sync_session(args.session_dir, max_gap_s=args.max_gap)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
