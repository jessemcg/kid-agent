"""Automated GTK settings acceptance on the existing desktop, with no model prompts."""
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import traceback
from unittest.mock import patch

from kid_agent.__main__ import modules
from kid_agent.agent.pi import PiError
from kid_agent.settings import Preferences, THINKING_LEVELS
from tests.local_provider import MODEL, PLAIN_MODEL, provider


def run():
    modules()
    from gi.repository import GLib
    from kid_agent.ui.window import App

    with ExitStack() as scope:
        temp = Path(scope.enter_context(TemporaryDirectory(prefix='ka-settings-')))
        source, requests = scope.enter_context(provider(lambda *_: ('Not requested', []), reasoning=True))
        scope.enter_context(patch.dict(os.environ, {
            'HOME': str(temp), 'PI_CODING_AGENT_DIR': str(source),
            **{f'XDG_{name}_HOME': str(temp / name.lower()) for name in ('CONFIG', 'DATA', 'CACHE', 'STATE')},
        }))
        app = App()
        app.set_application_id('com.mcglaw.KidAgentSettingsTest')
        stage = 0
        start = monotonic()
        result = 1

        def tick():
            nonlocal result, stage
            try:
                assert monotonic() - start < 35, 'Settings test timed out'
                window = app.get_active_window()
                if not window:
                    return True
                if stage == 0:
                    window.set_title('Kid Agent settings fixture')
                    window.settings()
                    dialog = window.dialog_settings
                    assert dialog.wikipedia.get_selected() == 0
                    dialog.wikipedia.set_selected(1)
                    assert dialog.value().wikipedia == 'articles' and not dialog.value().online
                    dialog.online.set_active(True)
                    dialog.save_button.emit('clicked')
                    assert 'Choose at least one' in dialog.feedback.get_label()
                    assert not dialog.dialog.get_can_close()
                    assert not (temp / 'config/kid-agent/settings.json').exists()
                    stage = 1
                elif stage == 1:
                    dialog = window.dialog_settings
                    if MODEL not in dialog.models:
                        return True
                    assert 'Choose at least one' in dialog.feedback.get_label(), 'Discovery hid a save error'
                    tutor = dialog.checks['tutor'][1]
                    effort = dialog.efforts['tutor'][1]
                    tutor.set_selected(dialog.model_ids['tutor'].index(PLAIN_MODEL))
                    assert not effort.get_sensitive()
                    tutor.set_selected(dialog.model_ids['tutor'].index(MODEL))
                    assert effort.get_sensitive()
                    effort.set_selected(THINKING_LEVELS.index('medium'))
                    dialog.save_button.emit('clicked')
                    assert 'Verify the selected accounts' in dialog.feedback.get_label()
                    dialog.eligible.set_active(True)
                    dialog.age.set_value(11)
                    dialog.wikipedia.set_selected(2)
                    with patch.object(Preferences, 'save', side_effect=OSError('fixture disk full')):
                        dialog.save_button.emit('clicked')
                    assert 'Not saved: fixture disk full' == dialog.feedback.get_label()
                    assert not dialog.dialog.get_can_close()
                    dialog.save_button.emit('clicked')
                    assert dialog.feedback.get_label().startswith('Saved.')
                    assert not dialog.save_button.get_sensitive()
                    assert dialog.dialog.get_can_close() and dialog.dialog.close()
                    assert Preferences.load() == window.preferences == Preferences(
                        age=11, online=True, tutor=MODEL, eligible_models=(MODEL,), tutor_thinking='medium', wikipedia='articles-and-pictures')
                    stage = 2
                elif stage == 2 and window.dialog_settings.closed:
                    window.settings()
                    stage = 3
                elif stage == 3:
                    dialog = window.dialog_settings
                    if MODEL not in dialog.models:
                        return True
                    assert not dialog.dirty and dialog.model_choice('tutor') == MODEL
                    assert dialog.wikipedia.get_selected() == 2
                    assert dialog.efforts['tutor'][1].get_selected() == THINKING_LEVELS.index('medium')
                    dialog.fill_models(None, PiError('Fixture catalog unavailable'))
                    assert 'Unavailable' in dialog.checks['tutor'][0].get_subtitle()
                    assert not dialog.efforts['tutor'][1].get_sensitive()
                    assert not dialog.dirty
                    dialog.online.set_active(False)
                    dialog.save_button.emit('clicked')
                    saved = Preferences.load()
                    assert not saved.online and saved.tutor == MODEL and saved.tutor_thinking == 'medium'
                    assert saved.wikipedia == 'articles-and-pictures'
                    assert dialog.dialog.get_can_close()
                    assert not requests, 'Settings must not send prompts'
                    result = 0
                    print('PASS: model discovery, reasoning, save errors, successful close/reopen, unavailable model preserved.', flush=True)
                    app.quit()
                    return False
                return True
            except Exception:
                traceback.print_exc()
                app.quit()
                return False

        GLib.timeout_add(100, tick)
        app.run(['kid-agent-settings-fixture'])
        return result


if __name__ == '__main__':
    raise SystemExit(run())
