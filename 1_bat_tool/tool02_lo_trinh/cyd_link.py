"""Report the PC/CYD HTTP link and CYD/F103 telemetry separately."""
from dataclasses import dataclass

LINK_WINDOW = 3.0


@dataclass(frozen=True)
class Link:
    ip: str | None = None
    status: dict | None = None
    received: float | None = None
    error: str = ''

    def success(self, ip, status, now):
        return Link(ip, status, now)

    def failure(self, ip, error):
        if self.ip == ip:
            return Link(ip, self.status, self.received, str(error))
        return Link(ip, error=str(error))

    def latest(self, ip, now):
        if self.ip != ip or self.received is None or not 0 <= now - self.received <= LINK_WINDOW:
            return None
        return self.status

    def describe(self, ip, now):
        status = self.latest(ip, now)
        if status is None:
            if ip and self.ip == ip and self.error:
                return f'CYD {ip}: chưa đọc được trạng thái ({self.error}) | F103: chưa xác định'
            return 'CYD: đang chờ phản hồi | F103: chưa xác định'
        if self.error:
            age = now - self.received
            return (f'CYD {ip}: đang đọc lại ({self.error}) | '
                    f'F103: dữ liệu gần nhất {age:.1f}s trước')
        ecu = status.get('ecu_online')
        f103 = 'online' if ecu is True else 'mất tín hiệu theo CYD' if ecu is False else 'chưa có dữ liệu'
        return f'CYD {ip}: online | F103: {f103}'
