"""Install V4 against the installed V3 source. No firmware changes."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import os
import sys

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / 'manifest.json').read_text(encoding='utf-8'))

def fingerprint(data):
    text = data.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def ensure_stopped():
    if os.name == 'nt':
        # A local socket timeout does not prove that a listener is absent.
        # Query the Windows TCP table and check for an ADAS Core in startup.
        command = r"""
$ErrorActionPreference = 'Stop'
try {
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
        Where-Object { $_.LocalPort -eq 38473 })
    $cores = @(Get-CimInstance Win32_Process -ErrorAction Stop |
        Where-Object {
            $_.Name -match '^python(?:w|[0-9.]*)?\.exe$' -and
            $_.CommandLine -match '(?:^|\s)-m\s+adas_core\.service(?:\s|$)'
        })
    if ($listeners.Count -gt 0 -or $cores.Count -gt 0) {
        $ids = @($listeners | ForEach-Object { $_.OwningProcess }) +
               @($cores | ForEach-Object { $_.ProcessId })
        Write-Output ('CORE_BUSY: ' + (($ids | Sort-Object -Unique) -join ', '))
        exit 3
    }
    Write-Output 'CORE_STOPPED'
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 2
}
"""
        try:
            result = subprocess.run(
                ['powershell.exe', '-NoProfile', '-NonInteractive',
                 '-Command', command],
                capture_output=True, text=True, errors='replace', timeout=30
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f'Cannot verify Core is stopped via Windows: {error}') from error
        if result.returncode == 0 and result.stdout.strip() == 'CORE_STOPPED':
            return
        if result.returncode == 3:
            raise RuntimeError('ADAS Core or port 38473 is still running. '
                               'Close all ADAS tools; restart Windows if needed. '
                               + result.stdout.strip())
        raise RuntimeError('Cannot verify Core is stopped via Windows: '
                           + (result.stderr.strip() or result.stdout.strip()
                              or f'exit {result.returncode}'))
    try:
        with socket.create_connection(('127.0.0.1',38473), timeout=.25):
            pass
    except ConnectionRefusedError:
        return
    except OSError as error:
        raise RuntimeError(f'Cannot verify Core is stopped: {error}') from error
    raise RuntimeError('ADAS Core is still running. Close all ADAS tools and stop its process.')

def write_atomic(dest,data):
    tmp=dest.with_name(dest.name+'.lka_v4_tmp')
    if tmp.exists():
        raise RuntimeError(f'Unexpected temporary file: {tmp}')
    try:
        tmp.write_bytes(data)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('root',nargs='?',default=r'D:\chat_lol')
    ap.add_argument('--check',action='store_true')
    args=ap.parse_args()
    root=Path(args.root).resolve()
    if not (root/'1_bat_tool/03_GIAM_SAT_TICH_HOP.bat').is_file():
        raise ValueError(f'Invalid project root: {root}')
    originals={}
    changes={}
    for rel,rule in SPEC.items():
        dest=root/rel
        before=dest.read_bytes() if dest.is_file() else None
        if dest.exists() and not dest.is_file():
            raise ValueError(f'Expected a file: {rel}')
        current=fingerprint(before) if before is not None else None
        if current == rule['after']:
            continue
        if current != rule['before']:
            if rule.get('optional'):
                print(f'OPTIONAL SKIP (source differs): {rel}')
                continue
            raise ValueError(f'Unexpected source version: {rel}; no files changed.')
        data=(HERE/'payload'/rel).read_bytes()
        if fingerprint(data)!=rule['after']:
            raise ValueError(f'Corrupt payload: {rel}')
        # Compile all payload before touching project.
        compile(data,str(dest),'exec')
        originals[rel]=before
        changes[rel]=data
    if args.check:
        print('CHECK PASS: '+(', '.join(changes) or 'Already installed'))
        return
    ensure_stopped()
    if not changes:
        print('INSTALL PASS: LKA_LIGHT_V4 (already installed)')
        return
    backup=root/'saoluu'/('LKA_LIGHT_V4_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    backup.mkdir(parents=True)
    for rel,before in originals.items():
        if before is not None:
            p=backup/rel
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(before)
    (backup/'manifest.json').write_text(json.dumps(
        {'root':str(root),'files':list(changes),'created':[r for r,b in originals.items() if b is None],
         'installed':{r:SPEC[r]['after'] for r in changes}},indent=2),encoding='utf-8')
    written=[]
    try:
        for rel,data in changes.items():
            dest=root/rel
            current=dest.read_bytes() if dest.is_file() else None
            if current!=originals[rel]:
                raise RuntimeError(f'File changed during install: {rel}')
            write_atomic(dest,data)
            written.append(rel)
        for rel in changes:
            data=(root/rel).read_bytes()
            compile(data,str(root/rel),'exec')
            if fingerprint(data)!=SPEC[rel]['after']:
                raise RuntimeError(f'Post-install verification failed: {rel}')
    except Exception:
        for rel in reversed(written):
            if originals[rel] is None:
                (root/rel).unlink(missing_ok=True)
            else:
                write_atomic(root/rel,originals[rel])
        raise
    print('INSTALL PASS: LKA_LIGHT_V4')
    print('BACKUP:',backup)

if __name__=='__main__':
    try:
        main()
    except Exception as error:
        print('INSTALL STOP:',error,file=sys.stderr)
        sys.exit(1)
