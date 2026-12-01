import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from kid_agent.learn.search import SearchError, installed, search


@unittest.skipUnless(os.environ.get('KID_TEST_SEARCH') == '1', 'set KID_TEST_SEARCH=1 for installed MCP + synthetic Tavily')
class SearchLive(unittest.TestCase):
    def test_tavily_success_no_results_and_quota_do_not_fallback(self):
        paid = []
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                if self.path != '/search' or self.headers.get('Authorization') != 'Bearer tvly-fixture-not-a-real-key':
                    self.send_error(400)
                    return
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                paid.append(body)
                if body['query'] == 'quota demo':
                    self.send_response(429)
                    value = {'detail': 'Quota reached'}
                else:
                    self.send_response(200)
                    value = {'query': body['query'], 'results': [] if body['query'] == 'empty demo' else [
                        {'url': 'https://science.nasa.gov/moon/', 'title': 'NASA: the Moon',
                         'content': 'Sunlight lights half of the Moon as it orbits Earth.', 'score': 0.94}]}
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())
        srv = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            program = installed()
            with TemporaryDirectory() as home:
                root = Path(home)
                env = {k: os.environ[k] for k in ('PATH','LANG','LD_LIBRARY_PATH') if k in os.environ}
                env.update(HOME=str(root), XDG_CONFIG_HOME=str(root/'config'), PI_CODING_AGENT_DIR=str(root/'pi'),
                           TAVILY_BASE_URL=f'http://127.0.0.1:{srv.server_port}', TAVILY_API_KEY='tvly-fixture-not-a-real-key')
                records = search('lunar phases', program=program, environment=env)
                self.assertEqual(records, [{'url': 'https://science.nasa.gov/moon/', 'title': 'NASA: the Moon',
                                            'snippet': 'Sunlight lights half of the Moon as it orbits Earth.'}])
                self.assertEqual(search('empty demo', program=program, environment=env), [])
                with self.assertRaisesRegex(SearchError, 'quota'):
                    search('quota demo', program=program, environment=env)
                self.assertEqual(len(paid), 3)
                self.assertTrue(all(x.get('include_raw_content') is not True and x['max_results'] == 5 for x in paid))
                del env['TAVILY_API_KEY']
                with self.assertRaisesRegex(SearchError, 'credentials'):
                    search('lunar phases', program=program, environment=env)
                self.assertEqual(len(paid), 3)
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join()
