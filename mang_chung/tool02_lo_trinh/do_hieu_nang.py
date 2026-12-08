"""A fixed live measurement window for a single switch configuration."""
from dataclasses import dataclass, field
from math import ceil

DURATION_SECONDS = 10.0


@dataclass
class Measurement:
    start: float
    lane_enabled: bool
    yolo_enabled: bool
    yolo_limit_fps: int
    lane_ms: list[float] = field(default_factory=list)
    yolo_ms: list[float] = field(default_factory=list)
    preview_frames: int = 0
    lane_submitted: int = 0
    yolo_submitted: int = 0

    @property
    def end(self):
        return self.start + DURATION_SECONDS

    def add_result(self, name, received, displayed):
        if self.start <= received <= displayed < self.end:
            values = self.lane_ms if name == 'lane' else self.yolo_ms
            values.append((displayed - received) * 1000)

    @staticmethod
    def summarize(values):
        if not values:
            return 0, ''
        ordered = sorted(values)
        return round(len(values) / DURATION_SECONDS, 2), round(ordered[ceil(.95 * len(values)) - 1], 1)

    def row(self):
        lane_fps, lane_p95 = self.summarize(self.lane_ms)
        yolo_fps, yolo_p95 = self.summarize(self.yolo_ms)
        return (
            self.lane_enabled, self.yolo_enabled, self.yolo_limit_fps,
            round(self.preview_frames / DURATION_SECONDS, 2),
            self.lane_submitted, len(self.lane_ms), lane_fps, lane_p95,
            self.yolo_submitted, len(self.yolo_ms), yolo_fps, yolo_p95,
        )
