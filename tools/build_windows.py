"""Build a Windows x64 ZIP from Windows, Linux or macOS.

python -m pip install ziglang==0.13.0
python tools/build_windows.py
python tools/smoke_windows.py dist/AINewsObserver-Windows-x64.zip

Use --runtime <file> to supply the same official CPython ZIP offline.
"""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
NAME = 'AINewsObserver'
ARCHIVE = f'{NAME}-Windows-x64.zip'
# https://www.python.org/downloads/release/python-31411/ · Windows embeddable package (64-bit)
RUNTIME_URL = 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip'
RUNTIME_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'

# Explicit list keeps data, local subscriptions, logs, caches and build outputs out.
APPLICATION = """
app.py collect.py editorial.py events.py feed_reader.py graph_catalog.py graph_data.py
importer.py site_reader.py store.py watch.py workflow.py
demo_news.json event_groups.json graph_terms.json headlines_zh.json history_sources.json
subscription_bundles.json watch_defaults.json
static/app.js static/index.html static/relation-graph.js static/styles.css
static/subscriptions.js static/watch.js static/templates.css static/status.js static/sample.html
""".split()


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def get_runtime(local):
    if local:
        payload = local.read_bytes()
    else:
        with urlopen(RUNTIME_URL, timeout=90) as stream:
            payload = stream.read(16_000_000)
    if checksum(payload) != RUNTIME_SHA256:
        raise SystemExit('CPython runtime checksum mismatch. No package was written.')
    with ZipFile(io.BytesIO(payload)) as archive:
        return {'runtime/' + path: archive.read(path) for path in archive.namelist()}


def compile_launcher():
    import ziglang

    zig = Path(ziglang.__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / (NAME + '.exe')
        subprocess.run([
            sys.executable, '-m', 'ziglang', 'cc', '-target', 'x86_64-windows-gnu',
            '-municode', '-Os', '-s', '-luser32', '-o', str(binary),
            str(TOOLS / 'windows_launcher.c'),
        ], check=True, env={**os.environ, 'SOURCE_DATE_EPOCH': '1767225600'})
        return {
            binary.name: binary.read_bytes(),
            'runtime/Zig-LICENSE.txt': (zig / 'LICENSE').read_bytes(),
            'runtime/MinGW-COPYING.txt': (zig / 'lib/libc/mingw/COPYING').read_bytes(),
        }


def package(destination, local):
    files = {'app/' + path: (ROOT / path).read_bytes() for path in APPLICATION}
    files['app/portable.py'] = (TOOLS / 'portable.py').read_bytes()
    for path, data in files.items():
        if path.endswith('.py'):
            compile(data, path, 'exec')
        if path.endswith('.json'):
            json.loads(data)
    if len(json.loads(files['app/subscription_bundles.json'])['bundles']) != 8:
        raise ValueError('Expected eight subscription templates')
    files['LICENSE'] = (ROOT / 'LICENSE').read_bytes()
    guide = (TOOLS / 'portable-guide.txt').read_text(encoding='utf-8')
    files['使用说明.txt'] = guide.replace('\n', '\r\n').encode('utf-8-sig')
    for command, flags in [('Demo', '--demo '), ('Start', '')]:
        line = f'@echo off\r\n"%~dp0{NAME}.exe" {flags}%*\r\nif errorlevel 1 pause\r\n'
        files[command + '-AINews.cmd'] = line.encode('ascii')
    files.update(get_runtime(local))
    files.update(compile_launcher())
    manifest = ''.join(f'{checksum(files[path])}  {path}\n' for path in sorted(files))
    files['SHA256SUMS.txt'] = manifest.encode('utf-8')
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / ARCHIVE
    with ZipFile(output, 'w') as archive:
        for path in sorted(files):
            info = ZipInfo(NAME + '/' + path, (2026, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 0x20
            archive.writestr(info, files[path], compress_type=ZIP_DEFLATED, compresslevel=9)
    digest = checksum(output.read_bytes())
    (destination / (ARCHIVE + '.sha256')).write_text(f'{digest}  {ARCHIVE}\n', encoding='ascii')
    print(f'{output}  {digest}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path)
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    package(args.out, args.runtime)
