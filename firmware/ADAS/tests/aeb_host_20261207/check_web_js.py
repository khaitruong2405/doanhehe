#!/usr/bin/env python3
"""Extract the actual C string literals, then check browser JS syntax with Node."""
import ast,re,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[4]
source=(root/"firmware/ESP32_CYD/main/gateway_index_html.h").read_text(encoding="utf-8")
literals=re.findall(r'^\s*("(?:\\.|[^"\\])*")\s*;?\s*$',source,re.M)
html="".join(ast.literal_eval(s) for s in literals)
scripts=re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>",html,re.S)
if not scripts:raise RuntimeError("No embedded JS extracted")
with tempfile.TemporaryDirectory() as d:
    for i,s in enumerate(scripts):
        p=Path(d)/f"web_{i}.js"
        p.write_text(s,encoding="utf-8")
        subprocess.run(["node","--check",str(p)],check=True)
print("Web CYD JavaScript syntax PASS")
