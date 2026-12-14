"""Disposable native game window; no messages from game JavaScript to GTK."""
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from .isolation import restrict_network
from .presentation import pixel_art, pixel_stage
from ..games.files import IMPORT_CREDITS, MIME, snapshot


# Compatibility for imported games' high-score/settings calls. This is a JS
# object in the game document, not WebKit storage, a host bridge or a save file.
IMPORT_STORAGE = '''(() => {
    const values = new Map();
    Object.defineProperty(window, 'localStorage', {configurable: true, value: {
        get length() { return values.size; },
        key(i) { return Array.from(values.keys())[i] ?? null; },
        getItem(k) { return values.get(String(k)) ?? null; },
        setItem(k, v) { values.set(String(k), String(v)); },
        removeItem(k) { values.delete(String(k)); },
        clear() { values.clear(); }
    }});
})();'''


def main():
    files = snapshot(Path(sys.argv[1]))
    title = sys.argv[2]
    restrict_network()  # before importing WebKit/GTK or starting GUI threads
    import gi
    for module, version in [('Gtk', '4.0'), ('Adw', '1'), ('WebKit', '6.0'), ('Soup', '3.0')]:
        gi.require_version(module, version)
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Soup, WebKit

    from .controller import Controller
    from .gamepad import standard_mode
    standard = standard_mode(files['index.html'])
    host = uuid4().hex
    origin = f'kidgame://{host}'
    csp = (f"default-src 'none'; script-src {origin} 'unsafe-inline' 'wasm-unsafe-eval'; "
           f"style-src {origin} 'unsafe-inline'; img-src {origin}; font-src {origin}; media-src {origin}; "
           f"connect-src {origin}; frame-src 'none'; worker-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'")

    def local(uri):
        try:
            url = urlsplit(uri)
            if url.scheme == 'kidgame' and url.netloc == host:
                return unquote(url.path).removeprefix('/') or 'index.html'
        except ValueError:
            pass
        return None

    def serve(request):
        name = local(request.get_uri())
        raw = files.get(name) if request.get_http_method() in ('GET', None) else None
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(raw if raw is not None else b'Not found'))
        response = WebKit.URISchemeResponse.new(stream, len(raw) if raw is not None else 9)
        content_type = MIME[Path(name).suffix] if raw is not None else 'text/plain'
        response.set_content_type(content_type)
        response.set_status(200 if raw is not None else 404, None)
        headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
        # Scheme responses need the literal header as well as the MIME property;
        # WebKit's stylesheet MIME check with nosniff uses the former.
        headers.append('Content-Type', content_type)
        headers.append('Content-Security-Policy', csp)
        headers.append('X-Content-Type-Options', 'nosniff')
        headers.append('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), display-capture=(), clipboard-read=(), clipboard-write=(), gamepad=()')
        response.set_http_headers(headers)
        request.finish_with_response(response)

    def activate(app):
        context = WebKit.WebContext.new()
        # WebKitGTK 6 removed the sandbox toggle; its Linux sandbox is on by default.
        # The parent allowlist does not pass any of WebKit's sandbox overrides.
        if hasattr(context, 'get_sandbox_enabled') and not context.get_sandbox_enabled():
            raise RuntimeError('WebKit’s process sandbox is not enabled.')
        context.register_uri_scheme('kidgame', serve)
        sec = context.get_security_manager()
        sec.register_uri_scheme_as_secure('kidgame')
        sec.register_uri_scheme_as_cors_enabled('kidgame')
        session = WebKit.NetworkSession.new_ephemeral()
        session.connect('download-started', lambda _, download: download.cancel())
        session.set_proxy_settings(WebKit.NetworkProxyMode.NO_PROXY, None)
        view = WebKit.WebView(web_context=context, network_session=session)
        script = Path(__file__).with_name('gamepad.js').read_text().replace('STANDARD_MODE', 'true' if standard else 'false')
        view.get_user_content_manager().add_script(WebKit.UserScript.new(
            script, WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))
        if IMPORT_CREDITS in files:
            view.get_user_content_manager().add_script(WebKit.UserScript.new(
                IMPORT_STORAGE, WebKit.UserContentInjectedFrames.TOP_FRAME,
                WebKit.UserScriptInjectionTime.START, None, None))
        settings = view.get_settings()
        for key in ('enable-developer-extras', 'enable-html5-database', 'enable-html5-local-storage',
                    'javascript-can-access-clipboard', 'javascript-can-open-windows-automatically',
                    'enable-gamepad', 'enable-media-stream', 'enable-webrtc', 'enable-media-capabilities', 'enable-dns-prefetching',
                    'allow-file-access-from-file-urls', 'allow-universal-access-from-file-urls'):
            if settings.find_property(key):
                settings.set_property(key, False)
        if settings.find_property('enable-webgl'):
            settings.set_property('enable-webgl', True)
        if settings.find_property('media-playback-requires-user-gesture'):
            settings.set_property('media-playback-requires-user-gesture', True)

        def policy(_view, decision, kind):
            if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
                request = decision.get_navigation_action().get_request()
                # Single entry document; no frame or external document navigation.
                if local(request.get_uri()) == 'index.html':
                    return False
            elif kind == WebKit.PolicyDecisionType.RESPONSE:
                resource = local(decision.get_request().get_uri())
                if (resource in files and decision.is_mime_type_supported()
                        and (resource == 'index.html' or not decision.is_main_frame_main_resource())):
                    return False
            decision.ignore()
            return True

        view.connect('decide-policy', policy)
        view.connect('create', lambda *_: None)
        view.connect('permission-request', lambda _, req: (req.deny(), True)[1])
        view.connect('run-file-chooser', lambda _, req: (req.cancel(), True)[1])
        view.connect('context-menu', lambda *_: True)
        if view.find_property('editable'):
            view.set_editable(False)
        win = Adw.ApplicationWindow(application=app, title=f'Kid Agent · {title}')
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        heading = Adw.WindowTitle(title=title, subtitle='Offline game · Esc to go back')
        bar.set_title_widget(heading)
        back = Gtk.Button(tooltip_text='Back to games (Escape)')
        back.update_property([Gtk.AccessibleProperty.LABEL], ['Back to games'])
        back_label = Gtk.Label(label='Back to games')
        back_icon = Gtk.Image.new_from_icon_name('go-previous-symbolic')
        back_icon.set_visible(False)
        back_content = Gtk.Box()
        back_content.append(back_icon)
        back_content.append(back_label)
        back.set_child(back_content)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 500sp'))
        narrow.add_setter(back_label, 'visible', False)
        narrow.add_setter(back_icon, 'visible', True)
        narrow.add_setter(heading, 'visible', False)
        win.set_size_request(320, 405)
        win.add_breakpoint(narrow)
        back.connect('clicked', lambda *_: win.close())
        bar.pack_start(back)
        controller = Controller(win, view, bar, standard)
        app.connect('shutdown', controller.close)
        toolbar.add_top_bar(bar)
        toolbar.set_content(pixel_stage(view) if pixel_art(files) else view)
        win.set_content(toolbar)

        def error(*_):
            controller.close()
            app.failed_game = True
            notice = Adw.StatusPage(title='This game could not run', description='Go back and try again. The player supports offline HTML games with local assets.')
            toolbar.set_content(notice)
            back.grab_focus()

        def loaded(_, ev):
            if ev == WebKit.LoadEvent.STARTED:
                controller.load(False)
            if ev == WebKit.LoadEvent.FINISHED and not getattr(app, 'failed_game', False):
                app.loaded_game = True
                controller.load(True)

        view.connect('web-process-terminated', error)
        view.connect('load-failed', lambda *_: (error(), True)[1])
        view.connect('load-changed', loaded)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        def key(_, code, _hardware, modifiers):
            if code == Gdk.KEY_Escape:
                if controller.popover.get_visible():
                    controller.popover.popdown()
                else:
                    win.close()
                return True
            if modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
                if Gdk.keyval_to_lower(code) in (Gdk.KEY_c, Gdk.KEY_x, Gdk.KEY_v, Gdk.KEY_Insert):
                    return True
            return False
        keys.connect('key-pressed', key)
        win.add_controller(keys)
        middle = Gtk.GestureClick(button=2, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        middle.connect('pressed', lambda g, *_: g.set_state(Gtk.EventSequenceState.CLAIMED))
        view.add_controller(middle)
        win.maximize()
        win.present()
        view.grab_focus()
        view.load_uri(origin + '/index.html')
        # stdin is a private lifeline, not an instruction channel. Parent death closes it.
        Thread(target=lambda: (os.read(0, 1), GLib.idle_add(win.close)), daemon=True).start()

    app = Adw.Application(application_id='com.mcglaw.KidAgent.Player', flags=Gio.ApplicationFlags.NON_UNIQUE)
    def start(app):
        try:
            activate(app)
        except Exception:
            import traceback
            traceback.print_exc()
            os._exit(2)
    app.connect('activate', start)
    code = app.run([sys.argv[0]])
    return 2 if getattr(app, 'failed_game', False) else code if getattr(app, 'loaded_game', False) else 3


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f'Player unable to start: {exc}', file=sys.stderr)
        raise SystemExit(2) from None
