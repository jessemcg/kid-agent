"""Scripted local OpenAI-compatible streaming provider; never calls the internet."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep

MODEL = 'kid-fixture/fixture'
PLAIN_MODEL = 'kid-fixture/plain'


@contextmanager
def provider(reply, *, reasoning=False, reasoning_sample=None, reasoning_delay=0):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path != '/v1/chat/completions':
                self.send_error(404)
                return
            if self.headers.get('Authorization') != 'Bearer kid-fixture-not-a-real-key':
                self.send_error(401)
                return
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(body)
            seq = len(requests)
            text, calls = reply(body, seq)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()

            def chunk(delta, reason=None):
                doc = {'id': f'msg_{seq}', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'fixture',
                       'choices': [{'index': 0, 'delta': delta, 'finish_reason': reason}]}
                self.wfile.write(f'data: {json.dumps(doc)}\n\n'.encode())
                self.wfile.flush()

            try:
                chunk({'role': 'assistant'})
                if reasoning_sample and reasoning and body['model'] == 'fixture':
                    chunk({'reasoning_content': reasoning_sample})
                    sleep(reasoning_delay)
                chunk({'content': text} if not calls else {'tool_calls': [
                    {'index': i, 'id': f'call_{seq}_{i}', 'type': 'function',
                     'function': {'name': n, 'arguments': json.dumps(a)}} for i, (n, a) in enumerate(calls)]})
                chunk({}, 'tool_calls' if calls else 'stop')
                self.wfile.write(b'data: [DONE]\n\n')
            except (BrokenPipeError, ConnectionResetError):
                pass  # An intentional Stop can close the stream during the delay.

    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    with TemporaryDirectory(prefix='ka-fixture-') as source:
        directory = Path(source)
        (directory / 'models.json').write_text(json.dumps({'providers': {'kid-fixture': {
            'baseUrl': f'http://127.0.0.1:{http.server_port}/v1', 'api': 'openai-completions',
            'apiKey': 'kid-fixture-not-a-real-key', 'models': [
                {'id': model, 'name': name, 'reasoning': thinks, 'input': ['text'],
                 'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0},
                 'contextWindow': 16000, 'maxTokens': 1200}
                for model, name, thinks in [('fixture', 'Kid fixture', reasoning), ('plain', 'Plain fixture', False)]]}}}))
        try:
            yield directory, requests
        finally:
            http.shutdown()
            http.server_close()
            thread.join()
