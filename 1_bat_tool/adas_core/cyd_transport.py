"""One persistent HTTP/1.1 connection owned by the Core scheduler.

Never replay a request after uncertain delivery. Close on protocol/network failure.
Socket timeouts retain the original per-endpoint limits, not a total deadline.
"""
import http.client

class CydTransport:
    def __init__(self):
        self.conn = None
        self.host = None
        self.opened = 0
        self.reused = 0
        self.completed = 0
        self.failed = 0

    def close(self):
        if self.conn is not None:
            self.conn.close()
        self.conn = None
        self.host = None

    def request(self, host, method, path, body=None, headers=None, *,
                timeout, limit):
        if self.conn is None or self.host != host:
            self.close()
            self.conn = http.client.HTTPConnection(host, 80, timeout=timeout)
            self.host = host
        conn = self.conn
        conn.timeout = timeout
        previous = conn.sock
        try:
            if previous is not None:
                previous.settimeout(timeout)
            h = dict(headers or {})
            h['Connection'] = 'keep-alive'
            conn.request(method, path, body, h)
            if previous is not None and conn.sock is previous:
                self.reused += 1
            else:
                self.opened += 1
            response = conn.getresponse()
            try:
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise ValueError(f'{path}: response too large')
                status = response.status
            finally:
                response.close()
            self.completed += 1
            # The library handles Connection: close; also close after rejection.
            if status != 200 or conn.sock is None:
                self.close()
            return status, data
        except Exception:
            self.failed += 1
            self.close()
            raise

    def diagnostics(self):
        return dict(opened=self.opened, reused=self.reused,
                    completed=self.completed, failed=self.failed)
