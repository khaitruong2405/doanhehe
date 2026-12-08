"""Apply to the project that already has the four-switch synchronization update."""
import argparse
import ast
from datetime import datetime
import json
from pathlib import Path
from shutil import copy2
import sys

MARK = 'ADAS_CORE_WEB_RELIABILITY_V2'


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Unexpected source near {old.splitlines()[0]!r}')
    return source.replace(old, new, 1)


def patch_client(source):
    return replace_once(source, "            env = os.environ.copy()\n",
                        "            env = os.environ.copy()\n"
                        "            env['PYTHONIOENCODING'] = 'utf-8:backslashreplace'\n")


def patch_settings(source):
    if 'ADAS_FEATURE_SYNC_V1' not in source:
        raise ValueError('Four-switch update is missing from settings.py')
    source = replace_once(source, 'def exchange(host,', '''class CydHTTPError(OSError):
    def __init__(self, path, status):
        super().__init__(f'{path} HTTP {status}')
        self.status = status


def exchange(host,''')
    source = replace_once(source, "raise OSError(f'{path} HTTP {r.status}')",
                          "raise CydHTTPError(path, r.status)")
    source = replace_once(source, '    def invalidate(self):', '''    def finish(self, result):
        if self.pending is not None:
            self.result = {**self.pending, 'result': result}
            self.pending = None

    def invalidate(self):''')
    source = replace_once(source, """        if self.pending:
            self.result = {**self.pending, 'result': 'Mất đồng bộ'}
            self.pending = None""", """        if self.pending:
            detail = self.pending.get('send_error')
            self.finish(f'Mất đồng bộ · {detail}' if detail else 'Mất đồng bộ')""")
    return replace_once(source, """            self.result = {**p, 'result': 'Quá hạn ACK'}
            self.pending = None""", """            detail = p.get('send_error')
            self.finish(f'Quá hạn ACK · {detail}' if detail else 'Quá hạn ACK')""")


def patch_capture(source):
    tree = ast.parse(source)
    core = next((node for node in tree.body
                 if isinstance(node, ast.ClassDef) and node.name == 'Core'), None)
    capture = next((node for node in core.body
                    if isinstance(node, ast.FunctionDef) and node.name == 'capture'), None) if core else None
    if capture is None:
        raise ValueError('Missing Core.capture')
    calls = [
        node for loop in capture.body if isinstance(loop, ast.While)
        for node in loop.body
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name) and node.value.func.id == 'thu_nhan_hinh_anh'
    ]
    if len(calls) != 1:
        raise ValueError('Unexpected camera call in Core.capture')
    call = calls[0]
    lines = source.splitlines(keepends=True)
    begin, end = call.lineno - 1, call.end_lineno
    indent = ' ' * call.col_offset
    lines[begin:end] = [
        indent + 'try:\n',
        *('    ' + line for line in lines[begin:end]),
        indent + 'except (OSError, UnicodeError, http.client.HTTPException) as error:\n',
        indent + "    self.events.put(('loi', f'Lỗi camera: {error}'))\n",
    ]
    return ''.join(lines)


def patch_service(source):
    source = replace_once(source, 'import logging\n', 'import logging\nimport socket\nimport sys\n')
    source = replace_once(source, 'from .settings import Settings, exchange, PATH, VERSION',
                          'from .settings import CydHTTPError, Settings, exchange, PATH, VERSION')
    source = patch_capture(source)
    source = replace_once(source, "                token = json.loads((ROOT/'mang_chung/config/gateway.local.json').read_text(\n                    encoding='utf-8-sig'))['token']",
                          """                token = json.loads((ROOT/'mang_chung/config/gateway.local.json').read_text(
                    encoding='utf-8-sig'))['token']
                if not isinstance(token, str) or not token or not token.isascii():
                    token = None""")
    start = source.index('        try:\n            if not token:', source.index('    def send_feature('))
    end = source.index('\n    def send_guidance(', start)
    source = source[:start] + '''        failure = None
        transport_error = None
        if not token:
            failure = 'Thiếu khóa ghép nối CYD trong gateway.local.json'
        elif test and payload['feature'] == 'lka' and payload['value']:
            failure = 'Camera đang ở chế độ thử màn hình'
        else:
            try:
                exchange(host, PATH, payload, token)
            except CydHTTPError as error:
                failure = {
                    400: 'CYD từ chối dữ liệu công tắc (HTTP 400)',
                    403: 'Khóa ghép nối CYD không khớp (HTTP 403)',
                    404: 'CYD thiếu API công tắc (HTTP 404)',
                    409: 'CYD bận hoặc trạng thái đã đổi (HTTP 409)',
                }.get(error.status)
                if not failure:
                    transport_error = str(error)
            except ERRORS as error:
                transport_error = str(error)
        with self.lock:
            pending = self.settings.pending
            if not pending or pending['id'] != payload['id']:
                return
            if failure:
                self.settings.finish(failure)
            elif transport_error:
                # Delivery is uncertain. A later correlated ACK can still succeed.
                pending['send_error'] = transport_error
''' + source[end:]
    source = replace_once(source, 'def main():\n    logging.basicConfig',
                          '''class CoreServer(ThreadingHTTPServer):
    def server_bind(self):
        exclusive = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)
        if exclusive is not None:
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    def handle_error(self, request, address):
        if isinstance(sys.exc_info()[1],
                      (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, address)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    logging.basicConfig''')
    source = replace_once(source, "server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)",
                          "server = CoreServer(('127.0.0.1', PORT), Handler)")
    return replace_once(source, "        # The existing Core still holds the singleton socket.\n        return",
                        "        LOG.info('ADAS Core: cannot bind local port %s', PORT)\n        return")


WEB = '''let webPairing="",featureMessage="",featureMessageUntil=0;
function reportFeature(text){
 featureMessage=text;featureMessageUntil=Date.now()+8000;auxNote(text);
}
async function webFeature(k) {
 if(auxBusy||auxPending||!auxReady||!auxFeatureKnown)return;
 const key=(webPairing||window.prompt("Nhap ma ghep noi ADAS")||"").trim();
 if(!key){reportFeature("Cần mã ghép nối để đổi công tắc");return}
 auxBusy=true;++auxEpoch;auxControls();
 const name=k.toLowerCase(),path="/api/car/adas";
 try{
  const current=await auxRequest(path,undefined,undefined,2800);
  if(current.features_protocol!==1)throw Error("CYD chưa có API đồng bộ 4 công tắc");
  if(!current.aeb_confirmed||current.pending)throw Error("F103 chưa sẵn sàng hoặc đang xử lý");
  const bytes=crypto.getRandomValues(new Uint8Array(8));
  const id=Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
  const value=!current[name];
  let reply=await auxRequest(path,{feature:name,value,boot:current.boot,revision:current.revision,id},key,2800);
  webPairing=key;
  reportFeature("Đang chờ F103 xác nhận "+k);
  for(let attempt=0;reply.ack!==id&&attempt<2;attempt++){
   await new Promise(resolve=>setTimeout(resolve,attempt===0?350:550));
   reply=await auxRequest(path,undefined,undefined,1500);
  }
  auxApply(reply);
  if(reply.ack!==id)throw Error("Chưa nhận ACK từ F103 cho "+k);
  if(reply.applied!==true||reply[name]!==value)throw Error("F103 chưa áp dụng "+k);
  reportFeature(k+(value?" đã bật":" đã tắt")+" · F103 xác nhận");
 }catch(e){
  if(e.message==="HTTP 403"){webPairing="";reportFeature("Sai mã ghép nối CYD (HTTP 403)")}
  else if(e.message==="HTTP 409")reportFeature("CYD bận hoặc trạng thái đã đổi (HTTP 409)");
  else if(e.name==="AbortError")reportFeature("CYD phản hồi quá chậm · kiểm tra trạng thái");
  else reportFeature(String(e.message||e));
 }finally{auxBusy=false;auxControls()}
}
'''


def patch_web(source):
    if 'let auxFeatureKnown=false;' not in source:
        raise ValueError('Four-switch update is missing from the CYD web source')
    start = source.index('"let webPairing=')
    end = source.index(r'"document.querySelectorAll(\"[data-feature]\").forEach(b=>{', start)
    source = source[:start] + ''.join(json.dumps(line, ensure_ascii=False)+'\n'
                                     for line in WEB.splitlines(keepends=True)) + source[end:]
    start = source.index('async function auxRequest(url,body,key){')
    end = source.index('  const opt=', start)
    header = source[start:end].replace('url,body,key', 'url,body,key,timeout=650')
    header = replace_once(header, 'setTimeout(()=>ac.abort(),650)', 'setTimeout(()=>ac.abort(),timeout)')
    source = source[:start] + header + source[end:]
    source = replace_once(source, 'renderSignals();renderFeatures();auxNote(lampValid?',
                          'renderSignals();renderFeatures();auxNote(Date.now()<featureMessageUntil?featureMessage:lampValid?')
    return source.replace(r'const k=b.dataset.feature;if(k===\"AEB\")return;', 'const k=b.dataset.feature;')


def apply(root):
    patches = {
        '1_bat_tool/adas_core/client.py': patch_client,
        '1_bat_tool/adas_core/settings.py': patch_settings,
        '1_bat_tool/adas_core/service.py': patch_service,
        'firmware/ESP32_CYD/main/gateway_index_html.h': patch_web,
    }
    updates = {}
    for name, patch in patches.items():
        path = root/name
        data = path.read_bytes()
        source = data.decode('utf-8-sig').replace('\r\n', '\n')
        if MARK in source:
            continue
        result = patch(source)
        if path.suffix == '.py':
            result += f'\n# {MARK}\n'
            ast.parse(result, filename=name)
        else:
            result += f'\n/* {MARK} */\n'
        if b'\r\n' in data:
            result = result.replace('\n', '\r\n')
        updates[name] = result.encode('utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'utf-8')
    if not updates:
        print('ADAS Core + CYD Web already updated.')
        return
    backup = root/'saoluu'/datetime.now().strftime('ADAS_Core_Web_%Y%m%d_%H%M%S_%f')
    for name in updates:
        saved = backup/name
        saved.parent.mkdir(parents=True, exist_ok=True)
        copy2(root/name, saved)
    changed = []
    try:
        for name, data in updates.items():
            destination = root/name
            temporary = destination.with_name(destination.name+'.adas_update.tmp')
            try:
                temporary.write_bytes(data)
                temporary.replace(destination)
                changed.append(name)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError:
        for name in changed:
            copy2(backup/name, root/name)
        raise
    print(f'ADAS Core + CYD Web updated. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    args = parser.parse_args()
    try:
        apply(args.project.resolve())
    except (OSError, ValueError, SyntaxError) as error:
        sys.exit(f'Update stopped: {error}')
