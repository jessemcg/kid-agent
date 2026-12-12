"""Authenticated, bounded, one-client IPC; callbacks originate off GTK."""
import hmac
import json
import os
from pathlib import Path
from queue import Queue, Empty, Full
import selectors
import socket
import struct
from threading import Event, Thread
import time
from uuid import uuid4

from ..paths import RESOURCES, atomic, run_dir
from ..settings import THINKING_LEVELS
from .limits import FRAME_LIMIT as LIMIT, VISUAL_BODY_LIMIT, VISUAL_SOURCE_LIMIT, check_submit, visual_text
from .openui import ENTRY, probe, stage
from .pi import FLAGS, PERSIST_DESKTOP, agent_env, executable, prepare, trusted_agent
from .policy import DESKTOP_TOOLS, IMPORT_INTERNAL, IMPORT_VARIANT, ROLES, guided_worker, prompt, worker_tools



class Bridge:
    def __init__(self, role, model, age, tool, event, *, tools=None, source=None, thinking='off',
                 variant=None, workspace=None, first_version=None, remember_desktop=False):
        if thinking not in THINKING_LEVELS:
            raise ValueError('Invalid reasoning effort.')
        self.visual_snapshot = self.visual_node = None
        self.role, self.model, self.tool, self.event = role, model, tool, event
        if variant is not None and (role != 'create-worker' or variant != IMPORT_VARIANT or tools is not None):
            raise ValueError('Invalid role variant.')
        self.variant = variant
        self.tools = worker_tools(variant=variant) if variant else ROLES[role] if tools is None else tools
        if not variant and self.tools.keys() & (worker_tools(variant=IMPORT_VARIANT).keys() - ROLES['create-worker'].keys()):
            raise ValueError('Import tools require the fixed import variant.')
        self.desktop = context7 = None
        self.docs_tools = ()
        if role in ('create-planner', 'create-worker'):
            packages = (source or trusted_agent()) / 'npm/node_modules'
            docs = packages / '@upstash/context7-pi/extensions/context7.ts'
            if docs.is_file():
                context7 = docs.resolve()
                self.docs_tools = ('resolve-library-id', 'query-docs')
            entry = packages / '@agent-sh/computer-use-linux/pi/extension/index.ts'
            if entry.is_file():
                self.desktop = entry.resolve()
            else:
                self.tools = {k: v for k, v in self.tools.items() if k not in ('open_playtest', 'open_prototype')}
        self.run, self.token = uuid4().hex, uuid4().hex + uuid4().hex
        self.dead = Event()
        self.out = Queue(8)
        self.tmp = run_dir('pi')
        try:
            root = Path(self.tmp.name)
            directory, self.cwd = prepare(root, model, source)
            if role == 'learn-tutor':
                profile = source or trusted_agent()
                optional = probe(profile)
                if optional.ready:
                    snapshot = root / 'openui'
                    try:
                        stage(snapshot, profile)
                    except (OSError, ValueError, RuntimeError):
                        pass  # an optional renderer must not prevent ordinary tutoring
                    else:
                        self.visual_snapshot, self.visual_node = snapshot, optional.node
            self.workspace = workspace
            if workspace is not None:
                if variant or role not in ('create-worker', 'create-planner'):
                    raise ValueError('Only ordinary Create sessions can use game workspaces.')
                self.cwd = workspace.start(root / 'game')
            sock_path = root / 'bridge.sock'
            self.listener = socket.socket(socket.AF_UNIX)
            self.listener.bind(str(sock_path))
            sock_path.chmod(0o600)
            self.listener.listen(1)
            self.listener.settimeout(0.15)
            prompt_file = root / 'policy.txt'
            atomic(prompt_file, prompt(role, age, variant=variant, first_version=first_version,
                                       tutor_visual=self.visual_snapshot is not None).encode())
            program = executable()
            self.env = agent_env(directory, program)
            if self.desktop and remember_desktop is True:
                self.env[PERSIST_DESKTOP] = '1'
            self.env.update(KID_AGENT_ROLE=role, KID_AGENT_RUN=self.run, KID_AGENT_TOKEN=self.token,
                            KID_AGENT_SOCKET=str(sock_path), KID_AGENT_MODEL=model, KID_AGENT_DESKTOP='1' if self.desktop else '0',
                            KID_AGENT_DOCS_TOOLS=json.dumps(self.docs_tools),
                            KID_AGENT_VARIANT=variant or '', KID_AGENT_TOOLS=json.dumps(self.tools, separators=(',', ':')))
            if self.visual_snapshot:
                self.env['KID_AGENT_VISUAL_POLICY'] = str(self.visual_snapshot / 'visual-policy.ts')
            self.argv = [program, *FLAGS,
                         *(['--extension', str(self.visual_snapshot / ENTRY)] if self.visual_snapshot else []),
                         *(['--extension', str(context7)] if context7 else []),
                         *(['--extension', str(self.desktop)] if self.desktop else []),
                         '--extension', str(RESOURCES / 'bridge.ts'), '--model', model,
                         '--thinking', thinking, '--system-prompt', str(prompt_file)]
            # The CLI allowlist persists after startup. Include the extension's
            # namespace so its loader can activate native tools during Create.
            desktop_allow = (['computer_use_linux_' + tool for tool in ('tools', *DESKTOP_TOOLS)]
                             if variant else ['computer_use_linux_*'])
            allowed = [*self.tools, *self.docs_tools, *(desktop_allow if self.desktop else []),
                       *(['render_widget'] if self.visual_snapshot else [])]
            self.argv += ['--tools', ','.join(allowed)] if allowed else ['--no-tools']
        except Exception:
            if hasattr(self, 'listener'):
                self.listener.close()
            self.tmp.cleanup()
            raise
        self.thread = Thread(target=self._run, daemon=True, name=f'kid-{role}')
        self.thread.start()

    def close(self):
        self.dead.set()

    def submit_visual(self, turn, request, target, body, *, authorize):
        if not self.visual_snapshot or not 0 < target < turn or not visual_text(body, VISUAL_BODY_LIMIT):
            raise ValueError('Invalid visual answer data.')
        self.out.put_nowait(('visual_submit', turn, request, (target, body), None, authorize, False))

    def submit(self, turn, request, text, tool=None, *, authorize=None, plan_message=False):
        if plan_message and not (self.role == 'create-planner' or self.role == 'create-worker'
                                 and guided_worker(self.tools)):
            raise ValueError('Only guided Create plan messages can use the larger text limit.')
        check_submit(text, plan_message=plan_message)
        self.out.put_nowait(('submit', turn, request, text, tool or self.tool, authorize, plan_message))

    def stop(self, turn, request):
        self.out.put_nowait(('stop', turn, request, None, None, None, False))

    def _run(self):
        conn = None
        requested = skipped_visual = None
        ready = ack = visual_turn = False
        tool = None
        jobs = Queue(80)
        results = Queue(80)
        canceled = Event()
        last_turn = 0
        startup = time.monotonic() + 20
        deadline = startup
        buffer = bytearray()
        calls = set()

        def tool_worker():
            # Serial for deterministic writes. The IPC reader can still handle
            # Stop, timeouts and reset during a slow trusted search call.
            while not self.dead.is_set():
                try:
                    ids, name, args, spec, call, fn, cancel = jobs.get(timeout=.15)
                except Empty:
                    continue
                if cancel.is_set() or self.dead.is_set():
                    continue
                try:
                    try:
                        if not set(spec['required']) <= args.keys() <= spec['properties'].keys():
                            raise ValueError('Invalid tool arguments.')
                        result = dict(ok=True, value=fn(name, args))
                    except (ValueError, OSError, KeyError, TypeError) as exc:
                        result = dict(ok=False, error=str(exc)[:300])
                except Exception:
                    result = dict(ok=False, error='The game tool could not complete this request.')
                except BaseException:
                    result = None  # An interrupted adapter takes the terminal failure path.
                while not cancel.is_set() and not self.dead.is_set():
                    try:
                        results.put((ids, call, result), timeout=.15)
                        break
                    except Full:
                        continue

        if self.tools:
            Thread(target=tool_worker, daemon=True, name='kid-role-tools').start()
        try:
            while not self.dead.is_set() and conn is None:
                if time.monotonic() > startup:
                    raise ValueError('Pi did not connect.')
                try:
                    conn, _ = self.listener.accept()
                except TimeoutError:
                    continue
            if conn is None:
                return
            _pid, uid, _gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                raise ValueError('Unexpected Pi peer.')
            conn.settimeout(2)

            def send(kind, turn, request, **fields):
                frame = dict(v=1, role=self.role, run=self.run, token=self.token, turn=turn, request=request, kind=kind, **fields)
                raw = json.dumps(frame, ensure_ascii=False, separators=(',', ':')).encode() + b'\n'
                if len(raw) >= LIMIT:
                    raise ValueError('Controller message exceeded its limit.')
                conn.sendall(raw)

            with selectors.DefaultSelector() as sel:
                sel.register(conn, selectors.EVENT_READ)
                while not self.dead.is_set():
                    now = time.monotonic()
                    if (not ready or requested) and now > deadline:
                        raise TimeoutError
                    try:
                        command, turn, req, text, handler, authorize, plan_message = self.out.get_nowait()
                    except Empty:
                        pass
                    else:
                        if command in ('submit', 'visual_submit') and ready and not requested and turn == last_turn + 1:
                            if authorize is not None and not authorize():
                                if command == 'visual_submit':
                                    skipped_visual = (turn, req)
                                    self.event('visual_skipped', turn, req, None)
                                    continue
                                self.event('rejected', turn, req, None)
                                return
                            visual_turn = command == 'visual_submit'
                            requested = (turn, req)  # mark uncertain before sending bytes
                            canceled = Event()
                            tool = handler
                            ack = False
                            deadline = now + 12
                            calls.clear()
                            if visual_turn:
                                send(command, turn, req, target=text[0], body=text[1])
                            else:
                                send(command, turn, req, text=text, **({'plan': True} if plan_message else {}))
                        elif command == 'stop' and requested == (turn, req):
                            canceled.set()
                            deadline = min(deadline, now + 8)
                            send(command, turn, req)
                        elif command != 'stop' or turn > last_turn and (turn, req) != skipped_visual:
                            raise ValueError('Unexpected controller state.')
                    try:
                        while True:
                            ids, call, result = results.get_nowait()
                            if ids == requested and not canceled.is_set():
                                if result is None:
                                    raise ConnectionError('Tool worker interrupted.')
                                send('tool_result', *ids, call=call, **result)
                    except Empty:
                        pass
                    if not sel.select(0.08):
                        continue
                    chunk = conn.recv(32768)
                    if not chunk:
                        raise ConnectionError
                    buffer.extend(chunk)
                    while b'\n' in buffer:
                        end = buffer.index(10)
                        if end >= LIMIT:
                            raise ValueError('Large Pi message.')
                        msg = json.loads(buffer[:end])
                        del buffer[:end+1]
                        if (not isinstance(msg, dict) or msg.get('v') != 1 or msg.get('run') != self.run
                                or msg.get('role') != self.role or not isinstance(msg.get('token'), str)
                                or not hmac.compare_digest(msg['token'], self.token)):
                            raise ValueError('Bridge identity mismatch.')
                        kind = msg.get('kind')
                        if not ready and kind == 'ready' and msg.get('turn') == 0 and msg.get('request') == '':
                            names = sorted([*self.tools, *self.docs_tools, *(['computer_use_linux_tools'] if self.desktop else [])])
                            registered = msg.get('all')
                            valid = (isinstance(registered, list) and set(names) <= set(registered)
                                     and all(n in names or self.desktop and n.startswith('computer_use_linux_')
                                             for n in registered))
                            if self.role == 'learn-tutor' and self.visual_snapshot:
                                # render_widget is registered but inactive during normal tutoring.
                                valid = (registered in (sorted([*names, 'render_widget']),
                                                        sorted([*names, 'openui_draw', 'render_widget']))
                                         and msg.get('visual_available') is True)
                            if (msg.get('model') != self.model or msg.get('tools') != names or not valid
                                    or msg.get('startup') != 'startup'):
                                raise ValueError('Pi model or tool set did not match this role.')
                            ready = True
                            self.event('ready', 0, '', None)
                        elif not requested or (msg.get('turn'), msg.get('request')) != requested:
                            raise ValueError('Unexpected Pi turn.')
                        elif kind == 'busy' and not ack:
                            ack = True
                            # Accepted Create turns run until settlement, Stop, or disconnect.
                            if not canceled.is_set():
                                deadline = (float('inf') if self.role in ('create-planner', 'create-worker')
                                            else time.monotonic() + (75 if visual_turn else 120))
                            self.event('busy', *requested, None)
                        elif kind == 'visual_completed' and visual_turn and ack:
                            artifact = msg.get('artifact')
                            if (not isinstance(artifact, dict) or artifact.keys() != {'source', 'lang'}
                                    or type(artifact['lang']) is not int or artifact['lang'] != 1
                                    or not visual_text(artifact['source'], VISUAL_SOURCE_LIMIT)):
                                raise ValueError('Invalid Pi visual result.')
                            last_turn, req = requested
                            requested = None
                            self.event('aborted' if canceled.is_set() else kind, last_turn, req,
                                       None if canceled.is_set() else artifact)
                        elif kind == 'tool' and ack and not visual_turn:
                            name, args, call = msg.get('name'), msg.get('args'), msg.get('call')
                            internal = IMPORT_INTERNAL if self.variant and self.desktop else {}
                            if not isinstance(name, str) or not isinstance(args, dict):
                                raise ValueError('Invalid Pi tool call.')
                            schema = self.tools[name][1] if name in self.tools else internal.get(name)
                            if (schema is None or not isinstance(call, str) or len(call) > 12 or call in calls
                                    or len(calls) >= (160 if internal else 80)):
                                raise ValueError('Invalid or excessive Pi tool calls.')
                            calls.add(call)
                            if not canceled.is_set():
                                jobs.put_nowait((requested, name, args, schema, call, tool, canceled))
                        elif kind in ('completed', 'aborted', 'failed', 'rejected') and (ack or kind == 'rejected'):
                            text = msg.get('text')
                            if kind == 'completed' and (visual_turn or not isinstance(text, str)
                                                        or not text.strip() or len(text) > 32000 or '\0' in text):
                                kind, text = 'failed', None
                            last_turn, req = requested
                            requested = None
                            canceled.set()
                            self.event(kind, last_turn, req, text)
                            if kind == 'rejected':
                                return
                        else:
                            raise ValueError('Invalid Pi event.')
                    if len(buffer) >= LIMIT:
                        raise ValueError('Large Pi message.')
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError, Full) as exc:
            if not self.dead.is_set():
                if requested:
                    self.event('unknown', *requested, None)
                else:
                    detail = str(exc) if isinstance(exc, ValueError) else 'Pi disconnected or did not start.'
                    self.event('unavailable', 0, '', detail[:200])
        finally:
            self.dead.set()
            if conn is not None:
                conn.close()
            self.listener.close()
            self.tmp.cleanup()
