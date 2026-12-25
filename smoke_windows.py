"""Offline checks of the unpacked portable ZIP. Windows executes the real EXE.
On other hosts only the packaged Python entry point runs, under the host Python.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, Request
from zipfile import ZipFile


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def unpack(package, folder):
    with ZipFile(package) as archive:
        entries = archive.namelist()
        check(len(set(entries)) == len(entries), 'Duplicate ZIP paths')
        for name in entries:
            path = name.split('/')
            check(path[0] == 'AINewsObserver' and '..' not in path and 'data' not in path
                  and '\\' not in name and ':' not in name, f'Unexpected path: {name}')
        archive.extractall(folder)
    root = folder / 'AINewsObserver'
    files = set()
    for row in (root / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        digest, name = row.split('  ', 1)
        check(f'AINewsObserver/{name}' in entries, name)
        check(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name)
        files.add(name)
    check(len(entries) == len(files) + 1, 'Unaccounted files')
    for name in ('AINewsObserver.exe', 'runtime/python314.dll', 'runtime/_sqlite3.pyd'):
        binary = (root / name).read_bytes()
        offset = int.from_bytes(binary[60:64], 'little')
        check(binary[:2] == b'MZ' and binary[offset:offset + 6] == b'PE\0\0\x64\x86', name)
    return root


def probe(root, demo):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    client = build_opener(ProxyHandler({}))

    def fetch(path, body=None):
        request = Request(base + path, None if body is None else json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json'})
        with client.open(request, timeout=3) as result:
            return result.read().decode()

    command = ([str(root / 'AINewsObserver.exe')] if os.name == 'nt' else
               [sys.executable, '-I', '-B', '-X', 'utf8', str(root / 'app' / 'portable.py')])
    command += ['--no-browser', '--no-scheduler', '--port', str(port)]
    if demo:
        command.append('--demo')
    with subprocess.Popen(command, cwd=root.parent) as server:
        try:
            for _ in range(100):
                check(server.poll() is None, 'Portable launcher exited early')
                try:
                    overview = json.loads(fetch('/api/overview'))
                    break
                except URLError as err:
                    if hasattr(err, 'code'):
                        raise
                    time.sleep(.1)
            else:
                raise TimeoutError('Local server did not start')
            check(overview['demo'] is demo, 'Incorrect database mode')
            check('AI 资讯观察室' in fetch('/'), 'Missing index page')
            for asset in ('app.js', 'status.js', 'sample.html', 'subscriptions.js', 'templates.css'):
                check(fetch('/' + asset).strip(), asset)
            check(len(json.loads(fetch('/api/sources'))['bundles']['items']) == 8, 'Templates')
            check(('AlphaFold' in fetch('/api/news?q=AlphaFold')) is demo, 'Demo separation')
            if demo:
                fetch('/api/reports', {'day': '2025-04-29'})
                check('Qwen3' in fetch('/api/reports/2025-04-29.md'), 'Offline report')
            db = 'demo.sqlite3' if demo else 'news.sqlite3'
            check((root / 'data' / db).is_file(), 'Database must be next to launcher')
        finally:
            if server.poll() is None:
                server.terminate()
            server.wait(timeout=8)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--require-exe', action='store_true')
    args = parser.parse_args()
    check(os.name == 'nt' or not args.require_exe, '--require-exe needs Windows x64')
    with tempfile.TemporaryDirectory() as temp:
        app = unpack(args.archive, Path(temp) / '试用 Windows')
        probe(app, demo=True)
        probe(app, demo=False)
        print('PASS: ' + ('Windows EXE' if os.name == 'nt' else 'host Python only (EXE not run)'))
