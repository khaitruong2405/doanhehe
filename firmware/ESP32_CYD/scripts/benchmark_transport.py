"""Read-only transport benchmark for a stationary, motor-disconnected model.
Requires websocket-client for WS. Never calls the vehicle control endpoint.
"""
import argparse
import csv
import http.client
import math
from pathlib import Path
import statistics
import struct
import time

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.1.196")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--interval-ms", type=int, default=100)
    args = parser.parse_args()
    if not 10 <= args.samples <= 1000 or not 100 <= args.interval_ms <= 5000:
        parser.error("samples 10..1000, interval-ms 100..5000")
    import websocket
    root = Path(__file__).resolve().parents[3]
    out = root / "data_chay" / "ket_qua" / "logs" / ("cyd_transport_" + time.strftime("%Y%m%d_%H%M%S") + ".csv")
    out.parent.mkdir(parents=True, exist_ok=True)

    def report(name, rows):
        values = sorted(r[2] for r in rows if r[3] == "OK")
        failures = len(rows) - len(values)
        if not values:
            print(name, "NO DATA", "errors=", failures)
            return
        def pct(p):
            return values[max(0, math.ceil(p*len(values))-1)]
        print(f"{name}: N={len(values)} errors={failures} median={statistics.median(values):.2f} "
              f"P95={pct(.95):.2f} P99={pct(.99):.2f} max={max(values):.2f} "
              f"stddev={statistics.pstdev(values):.2f} ms")

    with out.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["transport", "sequence", "rtt_ms", "result", "connection_ms"])
        for mode in ("HTTP_NEW", "HTTP_REUSE", "WS"):
            rows = []
            conn = None
            for seq in range(args.samples):
                payload = struct.pack("!Q", seq)
                start = time.perf_counter()
                connected = ""
                try:
                    if mode == "WS":
                        if conn is None:
                            conn = websocket.create_connection("ws://" + args.host + "/api/diag/ws",
                                timeout=2, http_proxy_host=None, http_no_proxy=[args.host])
                            connected = (time.perf_counter()-start)*1000
                        start_rtt = time.perf_counter()
                        conn.send_binary(payload)
                        reply = conn.recv()
                    else:
                        if conn is None:
                            conn = http.client.HTTPConnection(args.host, timeout=2)
                        if conn.sock is None:
                            conn.connect()
                            connected = (time.perf_counter()-start)*1000
                        start_rtt = start
                        conn.request("POST", "/api/diag/echo", payload,
                            {"Content-Type":"application/octet-stream",
                             "Connection":"close" if mode=="HTTP_NEW" else "keep-alive"})
                        response = conn.getresponse()
                        reply = response.read(64)
                        if response.status != 200:
                            raise OSError("HTTP " + str(response.status))
                    if reply != payload:
                        raise OSError("echo mismatch")
                    rtt = (time.perf_counter()-start_rtt)*1000
                    row = [mode, seq, round(rtt,3), "OK", connected]
                except Exception as exc:
                    row = [mode, seq, round((time.perf_counter()-start)*1000,3), str(exc), connected]
                    if conn is not None:
                        conn.close()
                    conn = None
                if mode == "HTTP_NEW" and conn is not None:
                    conn.close()
                    conn = None
                rows.append(row)
                writer.writerow(row)
                stream.flush()
                time.sleep(args.interval_ms/1000)
            if conn is not None:
                conn.close()
            report(mode, rows)
    print("CSV:", out)

if __name__ == "__main__":
    main()
