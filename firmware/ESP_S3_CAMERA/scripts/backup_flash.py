"""Read-only full flash backup in retryable chunks for native USB Serial/JTAG."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',default='COM6')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    size,chunk=16*1024*1024,256*1024
    if args.output.exists():raise FileExistsError(args.output)
    parts=args.output.with_suffix('.parts')
    parts.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256()
    for offset in range(0,size,chunk):
        part=parts/f'{offset:08x}.bin'
        if part.exists() and part.stat().st_size==chunk:
            digest.update(part.read_bytes())
            print(f'Resumed verified-size chunk {offset:#x}',flush=True)
            continue
        for attempt in range(3):
            run=subprocess.run([sys.executable,'-m','esptool','--chip','esp32s3','--port',args.port,
                '--baud','921600','--before','usb_reset','--after','hard_reset',
                'read_flash','--no-progress',str(offset),str(chunk),str(part)],
                capture_output=True,text=True,timeout=45)
            if run.returncode==0 and part.exists() and part.stat().st_size==chunk:break
            print(f'Retry chunk {offset:#x}, attempt {attempt+1}',flush=True)
        else:raise RuntimeError(f'Flash read failed at {offset:#x}; no flash written')
        digest.update(part.read_bytes())
        print(f'Backup {offset+chunk}/{size} bytes',flush=True)
    with args.output.open('xb') as target:
        for offset in range(0,size,chunk):target.write((parts/f'{offset:08x}.bin').read_bytes())
    subprocess.run([sys.executable,'-m','esptool','--chip','esp32s3','--port',args.port,
        '--before','usb_reset','--after','hard_reset','verify_flash','0',str(args.output)],check=True)
    args.output.with_suffix('.json').write_text(json.dumps({'bytes':size,'sha256':digest.hexdigest(),
        'chip':'esp32s3','port':args.port,'device_digest_verified':True,
        'note':'Private backup includes Wi-Fi firmware/NVS; do not publish.'},indent=2),encoding='utf-8')
    print('Full flash backup verified against device; SHA-256 saved',flush=True)


if __name__=='__main__':main()
