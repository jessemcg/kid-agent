"""Child-facing bounded topic search over the pinned trusted MCP adapter."""
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import subprocess
import time
from urllib.parse import urlsplit

from ..agent.pi import trusted_agent
from ..paths import run_dir, xdg

VERSION = '0.48.0'
MAX = 128 * 1024
SENSITIVE = re.compile(r'\b(?:suicide|kill myself|self.harm|porn|nudes?|sex|sexual|rape|gore|murder|shooting|bomb|terror|explosive|drug|fentanyl|my (?:full )?name|my (?:school|teacher|address|phone|password|mom|dad)|i am \d{1,2}|i live|i go to|abuse|credit card|address|phone number|password|social security|home alone)\b', re.I)
PRIVATE = re.compile(r'@|https?://|www\.|\d{3}[- ().]+\d{3}|[\x00-\x1f\x7f]')


class SearchError(ValueError):
    pass


def sensitive(text):
    return bool(SENSITIVE.search(text) or PRIVATE.search(text))


def topic(query):
    if not isinstance(query, str) or not 3 <= len(query) <= 120 or not re.fullmatch(r"[\w .,?'’()–-]+", query) or sensitive(query) or re.search(r'\d{3,}', query):
        raise SearchError('That topic is not sent to search. Ask a trusted adult if it is personal or sensitive.')
    return ' '.join(query.split())


def installed():
    paths = [xdg('DATA', '.local/share') / 'kid-agent-tools/search/node_modules/.bin/pi-web-access-mcp',
             trusted_agent() / 'npm/node_modules/.bin/pi-web-access-mcp',
             Path.home() / '.pi/agent/npm/node_modules/.bin/pi-web-access-mcp']
    found = shutil.which('pi-web-access-mcp')
    if found:
        paths.append(Path(found))
    for path in paths:
        if not path.is_file():
            continue
        path = path.resolve()
        try:
            meta = json.loads((path.parent.parent / 'package.json').read_bytes())
            if meta['name'] == 'pi-web-access' and meta['version'] == VERSION:
                return path
        except (OSError, KeyError, ValueError):
            continue
    raise SearchError(f'Tavily adapter is missing. Install Pi Web Access {VERSION} explicitly; see Installation & Updates.')


class Client:
    def __init__(self, program, cwd, env):
        node = shutil.which('node')
        if not node:
            raise SearchError('Node.js is missing; offline Play still works.')
        self.p = subprocess.Popen([node, str(program)], cwd=cwd, env=env, start_new_session=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.seq, self.buffer = 0, bytearray()
        self.deadline = time.monotonic() + 28

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.p.wait(timeout=3)
        self.p.stdin.close()
        self.p.stdout.close()

    def send(self, method, params=None, request=None):
        message = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            message['params'] = params
        if request is not None:
            message['id'] = request
        self.p.stdin.write(json.dumps(message).encode() + b'\n')

    def request(self, method, params):
        self.seq += 1
        self.send(method, params, self.seq)
        with selectors.DefaultSelector() as sel:
            sel.register(self.p.stdout, selectors.EVENT_READ)
            for _ in range(20):
                while b'\n' not in self.buffer:
                    remaining = self.deadline - time.monotonic()
                    if remaining <= 0 or not sel.select(remaining):
                        raise SearchError('Tavily search timed out.')
                    part = self.p.stdout.read(8192)
                    if not part or len(self.buffer) + len(part) > MAX:
                        raise SearchError('Tavily adapter did not return a bounded response.')
                    self.buffer.extend(part)
                end = self.buffer.index(10)
                response = json.loads(self.buffer[:end])
                del self.buffer[:end+1]
                if response.get('id') == self.seq:
                    if 'error' in response:
                        raise SearchError('Tavily adapter rejected the request.')
                    return response['result']
        raise SearchError('Tavily adapter sent too many unrelated messages.')


def as_text(result):
    content = result.get('content')
    if not isinstance(content, list) or len(content) != 1 or content[0].get('type') != 'text' or not isinstance(content[0].get('text'), str):
        raise SearchError('Unrecognized Tavily adapter response.')
    text = content[0]['text']
    lower = text.lower()
    if result.get('isError') or re.search(r'(?im)^\*\*error|^tavily (?:search failed|api error|api key)', text):
        if any(x in lower for x in ('quota', 'rate limit', '429', '432', '433', 'credits', 'usage limit')):
            raise SearchError('Tavily quota or rate limit reached.')
        if any(x in lower for x in ('api key', '401', '403', 'unauthorized', 'credential')):
            raise SearchError('Tavily credentials are missing or not accepted.')
        if 'timeout' in lower or 'timed out' in lower:
            raise SearchError('Tavily search timed out.')
        raise SearchError('Tavily search failed.')
    return text


def allowed_url(raw):
    try:
        url = urlsplit(raw)
        if (url.scheme not in ('https', 'http') or not url.hostname or url.username or url.password or url.port not in (80, 443, None)
                or not re.fullmatch(r'[a-z0-9.-]+', url.hostname) or '.' not in url.hostname or url.hostname.endswith(('.local', '.localhost', '.internal'))):
            return False
        try:
            ipaddress.ip_address(url.hostname)
        except ValueError:
            return True
    except ValueError:
        pass
    return False


def parse(text, full, query):
    head, sep, parts = full.partition('\n### ')
    found = re.search(r'(?m)^\*\*Provider:\*\* tavily\s*$', head)
    if not found or not head.startswith(f'## Results for: "{query}"\n'):
        raise SearchError('Unrecognized Tavily source format.')
    if not sep:
        return []
    records = []
    for row in parts.split('\n### '):
        title, _, rest = row.partition('\n')
        url, _, snippet = rest.partition('\n')
        url = url.strip()
        if not allowed_url(url) or not 1 <= len(title) <= 220 or len(url) > 1500:
            raise SearchError('Tavily did not return valid source entries.')
        # Match the displayed adapter source entries against the retrieved data, not the summary.
        if not re.search(r'(?m)^\s*' + re.escape(url) + r'\s*$', text):
            raise SearchError('Tavily source references did not agree.')
        snippet = ' '.join(snippet.strip().split())[:700]
        if snippet and not sensitive(title + ' ' + snippet):
            records.append({'title': title, 'url': url, 'snippet': snippet})
    if len(parts.split('\n### ')) > 5:
        raise SearchError('Tavily returned too many source entries.')
    return records


def search(query, *, program=None, environment=None):
    query = topic(query)
    source = environment if environment is not None else os.environ
    allowed = {'PATH', 'HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'LANG', 'LC_ALL', 'PI_CODING_AGENT_DIR',
               'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy', 'SSL_CERT_FILE'}
    env = {k: v for k, v in source.items() if k in allowed or k.startswith('TAVILY_')}
    with run_dir('search') as cwd:
        try:
            with Client(program or installed(), cwd, env) as client:
                client.request('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {},
                                              'clientInfo': {'name': 'kid-agent', 'version': '0.1'}})
                client.send('notifications/initialized')
                result = client.request('tools/call', {'name': 'web_search', 'arguments': {
                    'query': query, 'numResults': 5, 'includeContent': False, 'provider': 'tavily'}})
                text = as_text(result)
                if not re.search(r'(?im)^\*\*Provider:\*\* tavily\s*$', text):
                    raise SearchError('Tavily was not confirmed as the search provider.')
                if 'No results found.' in text or 'No sources returned.' in text:
                    return []
                ref = re.search(r'(?m)^Full search results are stored as responseId "([a-zA-Z0-9_-]{6,70})"\.', text)
                if not ref:
                    raise SearchError('Unrecognized Tavily response ID format.')
                full = as_text(client.request('tools/call', {'name': 'get_search_content', 'arguments': {
                    'responseId': ref[1], 'queryIndex': 0, 'offset': 0, 'limit': 14000}}))
                return parse(text, full, query)
        except SearchError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SearchError('Tavily adapter could not be used or returned an unrecognized format.') from exc
