"""Developer-only player capability/network check on an existing Linux desktop.

Press Space or click Run checks, inspect the statuses, then go back. A local HTTP
listener verifies no request arrives even though the fixture tries a fetch
and an external top-level navigation. No user data or remote traffic.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Thread

from kid_agent.player.launch import Player

HTML = b'''<!doctype html><html><head><meta charset="utf-8"><title>Player capability probe</title>
<link rel="stylesheet" href="style.css"></head><body><main><h1>Player capability probe</h1>
<p>Press Space or click Run checks.</p><button id="run">Run checks</button><p id="output">Waiting to start</p>
</main><script type="module" src="game.js"></script></body></html>'''
STYLE = b'body { font: 24px system-ui; background: #183451; color: #fff; padding: 2em } p { white-space: pre-line }'
JS = '''const target = EXTERNAL;
const canvas = () => document.createElement('canvas');
const result = document.getElementById('output');
let started = false;
async function run() {
    if (started) return;
    started = true;
    const report = t => result.textContent += t + '\\n';
    result.textContent = '';
    report('Canvas 2D: ' + Boolean(canvas().getContext('2d')));
    report('WebGL2: ' + Boolean(canvas().getContext('webgl2')));
    try {
      let audio = new AudioContext();
      await Promise.race([audio.resume(), new Promise((_, reject) => setTimeout(() => reject(), 1500))]);
      report('Web Audio state after key: ' + audio.state);
      await audio.close();
    } catch { report('Web Audio: unavailable in this session'); }
    try { report('Local Wasm: ' + Boolean((await WebAssembly.instantiateStreaming(fetch('minimal.wasm'))).instance)); }
    catch { report('Local Wasm: unavailable'); }
    try { await fetch(target); report('External fetch: UNSAFE'); }
    catch { report('External fetch: blocked'); }
    report('External navigation attempted; if you see this, it was blocked.');
    location.href = target;
}
addEventListener('keydown', e => { if (e.code === 'Space') run(); });
document.querySelector('#run').addEventListener('click', run);'''


def main():
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.end_headers()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    queue = Queue()
    files = {'index.html': HTML, 'style.css': STYLE,
             'game.js': JS.replace('EXTERNAL', repr(f'http://127.0.0.1:{srv.server_port}/external')).encode(),
             'minimal.wasm': b'\x00asm\x01\x00\x00\x00'}
    player = Player(files, 'Player capability probe', queue.put)
    try:
        code = queue.get(timeout=180)
        assert code == 0 and not requests, (code, requests)
        print('PASS: player exited cleanly and external HTTP listener received no requests.', flush=True)
    finally:
        if player.process.poll() is None:
            player.stop()
        srv.shutdown()
        srv.server_close()


if __name__ == '__main__':
    main()
