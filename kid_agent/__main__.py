import argparse
import sys


def modules():
    import gi
    for name, version in [('Gtk', '4.0'), ('Adw', '1'), ('Vte', '3.91'), ('WebKit', '6.0'), ('Soup', '3.0'), ('GdkPixbuf', '2.0')]:
        gi.require_version(name, version)
    from gi.repository import Adw, Gtk, Vte, WebKit, Soup, GdkPixbuf
    if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 5):
        raise RuntimeError('libadwaita 1.5 or newer is required.')
    return Adw, Gtk, Vte, WebKit, Soup, GdkPixbuf


def main(argv=None):
    if (sys.argv[1:] if argv is None else argv) == ['model-settings', '--stdin']:
        from .model_settings import main as settings_endpoint
        return settings_endpoint(['model-settings', '--stdin'])
    parser = argparse.ArgumentParser(prog='kid-agent')
    parser.add_argument('--check', action='store_true', help='Check packages and bundled resources without opening a window or initializing the game library')
    args = parser.parse_args(argv)
    try:
        modules()
        if args.check:
            from .games.catalog import check_sample
            from .games.files import validate
            from .games.history import HistoryError, check_git
            from .games.three import bundled_files
            from .agent.openui import check_bundle as check_visual_bundle
            from .agent.policy import IMPORT_VARIANT, ROLES, prompt, worker_tools
            from .learn.speech import check_bundle
            from .learn.starter_catalog import CardDeck
            from ctypes import CDLL
            import markdown_it
            CDLL('libseccomp.so.2')
            check_sample()
            print('Snake: files verified')
            validate(bundled_files(), entry=False)
            print('Three.js r187: files and license verified')
            check_bundle()
            print('Phonon 40M English: bundled model and both voices verified')
            for role in ROLES:
                prompt(role, 10)
            prompt('create-worker', 10, variant=IMPORT_VARIANT)
            worker_tools(variant=IMPORT_VARIANT)
            print('GitHub import: packaged builder skill available')
            check_visual_bundle()
            print('Visual answers: packaged policy and viewer available (optional Pi extension not required)')
            if len(CardDeck().cards()) != 3:
                raise ValueError('Missing bundled Learn starter cards.')
            try:
                check_git()
            except (OSError, HistoryError) as exc:
                print(f'Git check failed: {exc}', file=sys.stderr)
                return 1
            print('Git: available for local game history')
            print('GTK, Adwaita, VTE, WebKitGTK and resource checks passed.')
            return 0
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        print(f'Kid Agent cannot start: {exc}', file=sys.stderr)
        return 1
    from .ui.window import App
    return App().run(['kid-agent'])


if __name__ == '__main__':
    raise SystemExit(main())
