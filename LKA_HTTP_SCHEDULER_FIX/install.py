"""Install LKA scheduler into the existing project. No firmware writes."""
import argparse
import ast
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import socket
import sys

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / 'patch.json').read_text(encoding='utf-8'))
MODULE = '1_bat_tool/adas_core/cyd_scheduler.py'

def node(src, cls, method):
    tree=ast.parse(src)
    c=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==cls)
    return next(n for n in c.body if isinstance(n,ast.FunctionDef) and n.name==method)

def fingerprint(n):
    return hashlib.sha256(ast.dump(n,include_attributes=False).encode()).hexdigest()

def make_changes(root):
    result={}
    for rel, spec in SPEC.items():
        target=root/rel
        original=target.read_bytes()
        src=original.decode('utf-8-sig')
        for method, rule in spec['methods'].items():
            cls=spec['class']
            n=node(src,cls,method)
            new=rule['source']
            new_ast=node('class '+cls+':\n'+new,cls,method)
            if fingerprint(n)==fingerprint(new_ast):
                continue
            if fingerprint(n)!=rule['before']:
                # Only Core.cyd was reported edited after the review ZIP.
                # Accept its known polling implementation (including token cache
                # and altered sleep), but not unknown scheduler architecture.
                text=ast.get_source_segment(src,n) or ''
                if not (rel.endswith('/adas_core/service.py') and method=='cyd'
                        and "exchange(host, endpoint)" in text
                        and "'/api/car/status'" in text
                        and 'self.settings.accept(' in text
                        and 'self.send_feature(host, token)' in text
                        and 'self.send_guidance(host, token)' in text
                        and 'self.stop.wait(' in text
                        and 'self.voice_jobs' in text
                        and 'self.network_scheduler' not in text):
                    raise ValueError(f'Unexpected source version: {rel}::{method}. Export the current file; no files changed.')
            lines=src.splitlines(keepends=True)
            src=''.join(lines[:n.lineno-1])+new+''.join(lines[n.end_lineno:])
        compile(src,str(target),'exec')
        # Keep existing BOM and line-ending style.
        if b'\r\n' in original:
            src=src.replace('\r\n','\n').replace('\n','\r\n')
        output=src.encode('utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8')
        if output!=original:
            result[rel]=output
    path=root/MODULE
    new=(HERE/'cyd_scheduler.py').read_bytes()
    compile(new,str(path),'exec')
    if path.exists() and path.read_bytes()!=new:
        raise ValueError(f'Existing different module: {path}; no files changed.')
    if not path.exists():
        result[MODULE]=new
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('root',nargs='?',default=r'D:\chat_lol')
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    root=Path(args.root).resolve()
    if not (root/'1_bat_tool/03_GIAM_SAT_TICH_HOP.bat').is_file():
        raise ValueError(f'Project root is not valid: {root}')
    changes=make_changes(root)
    if args.check:
        print('CHECK PASS:',', '.join(changes) or 'already installed')
        return
    try:
        connection=socket.create_connection(('127.0.0.1',38473),timeout=.25)
    except OSError:
        pass
    else:
        connection.close()
        raise RuntimeError('ADAS Core still running on port 38473. Close it before installing.')
    if not changes:
        print('Already installed.')
        return
    backup=root/'saoluu'/('LKA_HTTP_SCHEDULER_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    backup.mkdir(parents=True)
    originals={}
    for rel in changes:
        dest=root/rel
        originals[rel]=dest.read_bytes() if dest.exists() else None
        if originals[rel] is not None:
            saved=backup/rel
            saved.parent.mkdir(parents=True,exist_ok=True)
            saved.write_bytes(originals[rel])
    (backup/'manifest.json').write_text(json.dumps({
        'root':str(root),'created':[r for r,v in originals.items() if v is None],
        'files':list(changes)},indent=2),encoding='utf-8')
    written=[]
    try:
        for rel,data in changes.items():
            dest=root/rel
            tmp=dest.with_name(dest.name+'.lka_install_tmp')
            try:
                tmp.write_bytes(data)
                tmp.replace(dest)
                written.append(rel)
            finally:
                if tmp.exists():tmp.unlink()
        for rel in changes:
            compile((root/rel).read_bytes(),str(root/rel),'exec')
    except Exception:
        for rel in reversed(written):
            dest=root/rel
            if originals[rel] is None:dest.unlink(missing_ok=True)
            else:dest.write_bytes(originals[rel])
        raise
    print('INSTALL PASS: LKA_HTTP_SCHEDULER_V1')
    print('Backup:',backup)
    print('Changed:',', '.join(changes))

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('INSTALL STOP:',exc,file=sys.stderr)
        sys.exit(1)
