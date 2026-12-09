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
    from gi.repository import GLib, Gtk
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
                    assert not dialog.general_section.get_expanded() and not dialog.model_section.get_expanded()
                    dialog.general_section.set_expanded(True)
                    assert dialog.folder_label.is_ancestor(dialog.general_section)
                    dialog.model_section.set_expanded(True)
                    assert dialog.general_section.get_parent() is dialog.model_section.get_parent() is dialog.sections
                    skills = dialog.update_row.get_prev_sibling()
                    assert skills.get_title() == 'Agent Skills' and skills.get_prev_sibling() is dialog.model_section
                    opener = skills.get_activatable_widget()
                    assert opener.get_label() == 'Open Folder' and not opener.get_child().get_wrap()
                    from kid_agent.paths import RESOURCES
                    with patch('kid_agent.ui.settings.Gio.AppInfo.launch_default_for_uri_async') as launch:
                        opener.emit('clicked')
                        assert launch.call_args.args[0] == (RESOURCES / 'skills').as_uri()
                    assert not dialog.dirty
                    assert not dialog.update_button.get_sensitive()
                    assert 'GitHub installer' in dialog.update_row.get_subtitle()
                    groups = []
                    for field in dialog.MODEL_FIELDS:
                        model = dialog.checks[field][1]
                        effort = dialog.efforts[field][1]
                        group = model.get_ancestor(Gtk.ListBox)
                        assert group is effort.get_ancestor(Gtk.ListBox) and group.has_css_class('boxed-list')
                        assert group.is_ancestor(dialog.model_section) and group not in groups
                        groups.append(group)
                    assert not hasattr(dialog, 'catalog_status')
                    assert dialog.voice.get_selected() == 0
                    assert not dialog.remember_desktop.get_active()
                    dialog.remember_desktop.set_active(True)
                    assert not window.preferences.remember_create_desktop
                    options = dialog.voice.get_model()
                    assert [options.get_string(i) for i in range(options.get_n_items())] == ['Zoey (female)', 'Easton (male)']
                    dialog.voice.set_selected(1)
                    assert window.preferences.learn_voice == 'zoey'
                    dialog.age.set_value(11)
                    assert not dialog.dialog.get_can_close()
                    assert not (temp / 'config/kid-agent/settings.json').exists()
                    stage = 1
                elif stage == 1:
                    dialog = window.dialog_settings
                    if MODEL not in dialog.models:
                        return True
                    assert dialog.dirty, 'Discovery lost the age change'
                    tutor = dialog.checks['tutor'][1]
                    effort = dialog.efforts['tutor'][1]
                    tutor.set_selected(dialog.model_ids['tutor'].index(PLAIN_MODEL))
                    assert not effort.get_sensitive()
                    tutor.set_selected(dialog.model_ids['tutor'].index(MODEL))
                    assert effort.get_sensitive()
                    effort.set_selected(THINKING_LEVELS.index('medium'))
                    with patch.object(Preferences, 'save', side_effect=OSError('fixture disk full')):
                        dialog.save_button.emit('clicked')
                    assert 'Not saved: fixture disk full' == dialog.feedback.get_label()
                    assert not dialog.dialog.get_can_close()
                    dialog.save_button.emit('clicked')
                    assert dialog.feedback.get_label().startswith('Saved.')
                    assert not dialog.save_button.get_sensitive()
                    assert dialog.dialog.get_can_close() and dialog.dialog.close()
                    assert Preferences.load() == window.preferences == Preferences(
                        age=11, tutor=MODEL, tutor_thinking='medium', learn_voice='easton', remember_create_desktop=True)
                    stage = 2
                elif stage == 2 and window.dialog_settings.closed:
                    window.settings()
                    stage = 3
                elif stage == 3:
                    dialog = window.dialog_settings
                    if MODEL not in dialog.models:
                        return True
                    assert not dialog.dirty and dialog.model_choice('tutor') == MODEL
                    assert dialog.remember_desktop.get_active()
                    dialog.remember_desktop.set_active(False)
                    assert dialog.dirty and Preferences.load().remember_create_desktop
                    dialog.dialog.force_close()
                    stage = 4
                elif stage == 4 and window.dialog_settings.closed:
                    window.settings()
                    stage = 5
                elif stage == 5:
                    dialog = window.dialog_settings
                    if MODEL not in dialog.models:
                        return True
                    assert not dialog.dirty and dialog.remember_desktop.get_active()
                    assert dialog.efforts['tutor'][1].get_selected() == THINKING_LEVELS.index('medium')
                    dialog.fill_models(None, PiError('Fixture catalog unavailable'))
                    assert 'unavailable' in dialog.checks['tutor'][0].get_label()
                    assert not dialog.efforts['tutor'][1].get_sensitive()
                    assert not dialog.dirty
                    dialog.age.set_value(12)
                    dialog.save_button.emit('clicked')
                    saved = Preferences.load()
                    assert saved.age == 12 and saved.tutor == MODEL and saved.tutor_thinking == 'medium'
                    assert saved.learn_voice == 'easton' and dialog.voice.get_selected() == 1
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
