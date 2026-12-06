"""One upstream camera stream shared between local Tool 01/02 processes."""
import json
import os
import struct
import threading
import time
from io import BytesIO
from pathlib import Path
from queue import Queue, Empty, Full
import msvcrt
from PIL import Image

CACHE=Path(__file__).resolve().parents[3]/'data_chay'/'camera_shared'


def latest(queue,value):
    try:queue.get_nowait()
    except Empty:pass
    try:queue.put_nowait(value)
    except Full:pass


def pack_frame(image,fps,stamp,devices):
    data=BytesIO();image.save(data,format='PNG',compress_level=1)
    meta=json.dumps(dict(stamp=stamp,fps=fps,devices=devices)).encode('utf-8')
    return struct.pack('<I',len(meta))+meta+data.getvalue()


def unpack_frame(payload):
    if len(payload)<4:raise ValueError('Incomplete shared frame')
    n=struct.unpack('<I',payload[:4])[0]
    if n>4096 or len(payload)<=4+n:raise ValueError('Invalid shared frame')
    meta=json.loads(payload[4:4+n]);image=Image.open(BytesIO(payload[4+n:])).convert('RGB')
    return image,float(meta['fps']),float(meta['stamp']),meta.get('devices',{})


def receive_shared(stop,frames,messages,direct):
    CACHE.mkdir(parents=True,exist_ok=True)
    lockpath=CACHE/'upstream.lock';snapshot=CACHE/'latest.bin'
    # Keep the lock file in place: removing it could permit two different locks.
    with lockpath.open('a+b') as lock:
        if lockpath.stat().st_size==0:lock.write(b'0');lock.flush()
        last_stamp=None;devices_seen={}
        while not stop.is_set():
            owner=False
            try:
                lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);owner=True
            except OSError:pass
            if not owner:
                try:
                    image,fps,stamp,devices=unpack_frame(snapshot.read_bytes())
                    if 0<=time.monotonic()-stamp<=.5 and stamp!=last_stamp:
                        latest(frames,(image,fps,stamp));last_stamp=stamp
                        for key,value in devices.items():
                            if devices_seen.get(key)!=value:messages.put((key,value));devices_seen[key]=value
                except (OSError,ValueError,KeyError,TypeError):pass
                stop.wait(.04);continue
            worker=None;local_stop=threading.Event()
            try:
                while not stop.is_set():
                    inbound=Queue(1);events=Queue();devices={}
                    worker=threading.Thread(target=direct,args=(local_stop,inbound,events),daemon=True);worker.start()
                    published=0.
                    while not stop.is_set() and (worker.is_alive() or not inbound.empty()):
                        try:
                            while True:
                                kind,value=events.get_nowait()
                                if kind in ('ip','cyd_ip'):devices[kind]=value
                                if kind!='ket_thuc':messages.put((kind,value))
                        except Empty:pass
                        try:image,fps,stamp=inbound.get(timeout=.05)
                        except Empty:continue
                        latest(frames,(image,fps,stamp))
                        if stamp-published>=.06:
                            temp=CACHE/('latest.'+str(os.getpid())+'.tmp')
                            try:
                                temp.write_bytes(pack_frame(image,fps,stamp,devices));os.replace(temp,snapshot);published=stamp
                            except OSError:pass
                    # Drain final error, which may arrive just as the worker exits.
                    try:
                        while True:
                            kind,value=events.get_nowait()
                            if kind!='ket_thuc':messages.put((kind,value))
                    except Empty:pass
                    if not stop.is_set():
                        messages.put(('trang_thai','Đang kết nối lại camera; đóng cửa sổ xem camera cũ nếu đang mở.'))
                        stop.wait(1.)
            finally:
                local_stop.set()
                if worker is not None:worker.join(timeout=6.)
                lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
