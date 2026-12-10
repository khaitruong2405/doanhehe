"""Foreground Windows audio listener; no camera, motor, or background Core.

One owner, read-only CYD polling, existing MP3 clips, AEB preempts other clips.
Run independently of Tools 1/2/3. Ctrl+C stops playback.
"""
from adas_core.paths import RUNTIME
import argparse
import ctypes
import time
from pathlib import Path
from adas_core.tool_protocol import exchange

CLIPS = ("aeb", "fcw", "ldw_left", "ldw_right", "lka")

def active_events(data):
    if data.get("voice_protocol") != 1:
        return set()
    events = set()
    if data.get("aeb_active") is True:
        events.add("aeb")
    if type(data.get("fcw_level")) is int and data["fcw_level"] in (1, 2):
        events.add("fcw")
    side = data.get("ldw_side")
    if type(side) is int and side in (-1, 1):
        events.add("ldw_left" if side == -1 else "ldw_right")
    if data.get("lka_active") is True:
        events.add("lka")
    return events

class Arbitration:
    def __init__(self):
        self.played = set()
    def choose(self, active, playing=None):
        self.played.intersection_update(active)
        # While AEB is active, no lower priority clip may play.
        if "aeb" in active:
            return "aeb" if "aeb" not in self.played else None
        if playing in active:
            return None
        return next((name for name in CLIPS if name in active and name not in self.played), None)
    def started(self, name):
        self.played.add(name)

class Player:
    def __init__(self, root):
        self.root = root
        self.current = None
        self.mci = ctypes.windll.winmm.mciSendStringW
    def command(self, command, check=True):
        buf = ctypes.create_unicode_buffer(128)
        result = self.mci(command, buf, len(buf), None)
        if check and result:
            raise OSError(f"MCI {result}: {command}")
        return buf.value
    def stop(self):
        if self.current:
            self.command("stop adas_voice", False)
            self.command("close adas_voice", False)
        self.current = None
    def playing(self):
        if self.current and self.command("status adas_voice mode", False) != "playing":
            self.stop()
        return self.current
    def play(self, name):
        self.stop()
        path = self.root / (name + ".mp3")
        if not path.is_file():
            raise FileNotFoundError(path)
        self.command(f'open "{path}" type mpegvideo alias adas_voice')
        self.current = name
        try:
            self.command("play adas_voice")
        except Exception:
            self.stop()
            raise

def main():
    import msvcrt
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True, help="CYD IPv4 address")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    run = RUNTIME
    run.mkdir(parents=True,exist_ok=True)
    with (run / "voice_listener.lock").open("a+b") as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b"0"); lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit("Audio listener already running")
        player = Player(root / "firmware/ESP32_CYD/audio/voice")
        policy = Arbitration()
        print("ADAS laptop voice; Ctrl+C to stop", flush=True)
        try:
            while True:
                try:
                    data = exchange(args.host, "/api/car/speaker")
                    if data.get("voice_protocol") != 1:
                        raise OSError("CYD voice protocol missing")
                    active = active_events(data)
                    playing = player.playing()
                    if playing and (playing not in active or ("aeb" in active and playing != "aeb")):
                        player.stop()
                        playing = None
                    name = policy.choose(active, playing)
                    if name:
                        player.play(name)
                        policy.started(name)
                        print(name, flush=True)
                except (OSError, ValueError) as exc:
                    player.stop()
                    print(f"Voice unavailable: {exc}", flush=True)
                    time.sleep(.5)
                time.sleep(.15)
        except KeyboardInterrupt:
            pass
        finally:
            player.stop()

if __name__ == "__main__":
    main()
