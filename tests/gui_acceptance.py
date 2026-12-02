"""Local interactive acceptance: run on existing desktop with temporary app data.

Watch Learn and the first plan. Press Space then Escape in each game preview.
No hosted model, search, or image calls.
"""
from collections import Counter
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest.mock import patch

from kid_agent.__main__ import modules
from kid_agent.games.files import snapshot
from kid_agent.settings import Preferences
from tests.local_provider import MODEL, provider

GAME = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Jumping Frogs</title>
<link rel="stylesheet" href="style.css"></head><body><main><h1>Jumping Frogs</h1>
<p id="score">Jumps: 0</p><p>Press Space to jump.</p></main><script type="module" src="game.js"></script></body></html>'''
GAME_JS = "import { update } from './score.js';\naddEventListener('keydown', e => {if(e.code==='Space'){e.preventDefault(); update();}});"
SCORE_JS = "let n=0; export function update(){document.querySelector('#score').textContent = `Jumps: ${++n}`;}"
CSS = 'body { font: 28px system-ui; margin: 10vh 2em; color: #fff; background:#174437; }'
PLAN = {'title':'Jumping Frogs', 'goal':'Jump with the frog.', 'controls':'Space or tap.', 'check':'Press Space and see Jumps: 1.',
        'changes':'Display a frog jump counter using local JavaScript modules. Keep the game offline.'}


def text_content(payload):
    return payload if isinstance(payload, str) else ' '.join(x.get('text','') for x in payload)


def run():
    modules()
    from gi.repository import Adw, Gio, GLib, Gtk
    from tests.conversation_acceptance import content, picture_fixture
    from kid_agent.ui.window import App
    from kid_agent.learn import wikimedia as web
    from kid_agent.learn.turn import UNCHECKED
    from tests.wiki_fixtures import PHASE, pages, wiki
    from kid_agent.ui import conversation as conversation_ui, learn as learn_ui
    counts = Counter()
    approved = []
    result = 1
    def replies(body, seq):
        names = {t['function']['name'] for t in body.get('tools', [])}
        messages = body['messages']
        tail = messages[-1]
        if not names and text_content(tail['content']).startswith('Themes: '):
            counts['starters'] += 1
            return '["Why does fog hug the ground?", "How do geckos climb walls?", "Why do shadows change size?"]', []
        if 'search_topic' in names:
            counts['learn'] += 1
            if counts['learn'] == 1:
                return '', [('search_topic', {'query':'lunar phases', 'visual_focus':'Moon phases'})]
            if counts['learn'] == 2:
                return '# Moon phases\n**Sunlight** lights half the Moon at a time [1]. What might a full Moon look like?', []
            if counts['learn'] == 4:
                return '', [('search_topic', {'query':'Mars surface'})]
            return 'It looks **round** [9]. What else might you notice?', []
        if 'offer_plan' in names:
            counts['planner'] += 1
            if tail['role'] == 'tool':
                return 'Here is the plan. You can change it, or choose Make this game.', []
            if 'Jump' not in text_content(tail['content']):
                return '', [('offer_choices', {'first':'Jump with Space', 'second':'Run with arrows'})]
            return '', [('offer_plan', PLAN)]
        if 'write_file' in names:
            counts['builder'] += 1
            if tail['role'] == 'tool':
                return 'The copy is ready for your manual try.', []
            approved.append(text_content(tail['content']))
            return '', [('write_file', {'path':path,'text':contents}) for path,contents in (
                ('index.html',GAME), ('style.css',CSS), ('game.js',GAME_JS), ('score.js',SCORE_JS))] + [('submit_preview', {})]
        counts['hint'] += 1
        return ('Try taking the first corner slowly.' if counts['hint'] == 1 else 'Use short, gentle turns.'), []

    with ExitStack() as scope:
        temp = Path(scope.enter_context(TemporaryDirectory(prefix='ka-accept-')))
        source, requests = scope.enter_context(provider(replies))
        scope.enter_context(patch.dict(os.environ, {k: str(temp / v) for k,v in
            [('HOME','home'), ('XDG_CONFIG_HOME','config'), ('XDG_DATA_HOME','data'), ('XDG_CACHE_HOME','cache'), ('XDG_STATE_HOME','state')]} |
            {'PI_CODING_AGENT_DIR':str(source)}))
        scope.enter_context(patch.object(web, 'api', side_effect=lambda _, p, *_a: pages(wiki(PHASE)) if p['gsrsearch'] == 'lunar phases' else pages()))
        (temp / 'home').mkdir()
        def fixture_picture(context, seen, allowed):
            if context.lookups[0].visual_focus == 'Moon phases' and allowed():
                return picture_fixture('moon')
            return None
        scope.enter_context(patch.object(learn_ui, 'find_picture', fixture_picture))
        worker_render, release_worker = Event(), Event()
        parse = conversation_ui.parts
        def delay_worker(answer):
            if answer == 'The copy is ready for your manual try.' and not release_worker.is_set():
                worker_render.set()
                release_worker.wait(20)
            return parse(answer)
        scope.enter_context(patch.object(conversation_ui, 'parts', delay_worker))
        scope.callback(release_worker.set)
        Preferences(age=10, online=True, wikipedia='articles-and-pictures', tutor=MODEL, planner=MODEL, builder=MODEL,
                    eligible_models=(MODEL,)).save()
        app = App()
        app.set_application_id('com.mcglaw.KidAgent.GuiFixture')
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        if os.environ.get('KID_GUI_LIGHT') == '1':
            def accessible_preview(*_):
                Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
                Gtk.Settings.get_default().set_property('gtk-font-name', 'Sans 16')
            app.connect('startup', accessible_preview)
        stage = 0
        timing = monotonic()
        starter = None
        original = None
        completion = False
        def jump(next_stage):
            nonlocal stage, timing
            print(f'GUI acceptance stage {stage} passed', flush=True)
            stage = next_stage
            timing = monotonic()
        def check():
            nonlocal result, starter, original, completion
            w = app.get_active_window()
            if not w:
                return True
            learn = w.learn.conversation
            create = w.create
            if monotonic() - timing > (100 if stage in (9,13) else 29):
                raise AssertionError((stage, learn.status.get_label(), create.conversation.status.get_label()))
            if stage == 0 and len(learn.choice_labels) == 3:
                assert counts['starters'] == 1
                starter = next(w.catalog.starters())
                original = snapshot(starter.files)
                learn.entry.set_text('Why does the Moon change shape?')
                learn.send()
                jump(1)
            elif stage == 1 and learn.references.get_visible():
                if 'Picture:' not in learn.reference_list.get_last_child().get_label():
                    return True
                frame = learn.picture_area.get_first_child()
                if not frame.has_css_class('conversation-photo') or not frame.get_width():
                    return True
                assert '[1]' not in content(learn)
                assert 'Lunar phase' in learn.reference_list.get_first_child().get_label()
                picture = frame.get_last_child()
                assert (frame.get_width(), frame.get_height()) == (215, 215)
                assert (picture.get_width(), picture.get_height()) == (215, 215)
                assert picture.get_content_fit() == Gtk.ContentFit.COVER and picture.get_alternative_text()
                assert learn.picture_area.get_last_child().get_label() == picture.get_alternative_text()
                credit = learn.reference_list.get_last_child()
                assert credit.get_selectable()
                assert all(piece in credit.get_label() for piece in ('Picture:', 'https://commons.wikimedia.org/wiki/File:moon.png', 'Fixture Artist'))
                learn.entry.set_text('Only a draft')
                initial_pid = learn.pid
                learn.stack.set_visible_child_name('pi')
                assert not learn.terminal.get_input_enabled()
                learn.stack.set_visible_child_name('answer')
                assert learn.entry.get_text() == 'Only a draft' and learn.pid == initial_pid and counts['learn'] == 2
                learn.entry.set_text('What about a crescent?')
                learn.send()
                jump(2)
            elif stage == 2 and 'What else might you notice?' in content(learn):
                assert all(old not in content(learn) for old in ('[9]', 'Moon phases', 'Sources returned'))
                assert learn.picture_area.get_first_child() is None and learn.answer_note.get_label() == UNCHECKED
                w.learn.reset()
                assert not learn.picture_area.get_visible() and learn.pid is None
                learn.entry.set_text('Why is Mars red?')
                learn.send()
                jump(3)
            elif stage == 3 and 'What else might you notice?' in content(learn):
                if w.learn.picture_cancel is not None:
                    return True
                assert learn.picture_area.get_first_child() is None and learn.answer_note.get_visible()
                learn.reset_button.emit('clicked')
                assert w.get_visible_dialog() is None and not learn.picture_area.get_visible()
                w.stack.set_visible_child_name('play')
                jump(3.05)
            elif stage == 3.05 and not learn.reset_button.get_mapped():
                w.play.hint(starter)
                jump(3.1)
            elif stage == 3.1:
                hint, = w.play.hints
                assert hint.stop_button.get_label() == 'Stop'
                hint.entry.set_text('How should I begin?')
                hint.send()
                assert hint.spinner.get_spinning() and hint.stack.get_visible_child_name() == 'pi'
                jump(3.2)
            elif stage == 3.2:
                hint, = w.play.hints
                if 'first corner' in content(hint):
                    assert not hint.busy and hint.stack.get_visible_child_name() == 'answer'
                    hint.entry.set_text('What about turning?')
                    hint.send()
                    jump(3.3)
            elif stage == 3.3:
                hint, = w.play.hints
                if 'gentle turns' in content(hint):
                    assert 'first corner' not in content(hint) and counts['hint'] == 2
                    w.get_visible_dialog().force_close()
                    w.settings()
                    jump(4)
            elif stage == 4 and not w.dialog_settings.updating and MODEL in w.dialog_settings.models:
                w.dialog_settings.dialog.close()
                create.select(None)
                jump(5)
            elif stage == 5 and create.game and not create.opening:
                assert create.conversation.stop_button.get_label() == 'Stop'
                create.idea('What could I make?')
                jump(6)
            elif stage == 6 and create.conversation.choices.get_visible():
                create.idea('Jump with Space')
                jump(7)
            elif stage == 7 and create.plan:
                assert not approved and not w.catalog.projects(kept_only=True)[0]
                assert b'Your game starts here' in snapshot(create.game.files)['index.html']
                create.make()
                create.make()  # cannot start another worker
                jump(8)
            elif stage == 8 and worker_render.is_set() and not release_worker.is_set():
                conv = create.conversation
                assert create.building and create.candidate is None and conv.pid is None and conv.bridge is None
                assert conv.spinner.get_spinning() and not conv.entry.get_sensitive()
                assert 'Here is the plan' in content(conv)
                release_worker.set()
            elif stage == 8 and create.candidate:
                conv = create.conversation
                assert content(conv) == 'The copy is ready for your manual try.'
                assert conv.stack.get_visible_child_name() == 'answer' and not conv.spinner.get_spinning()
                assert conv.locked and not conv.entry.get_sensitive()
                assert not create.plan_area.get_last_child().get_child_at_index(1).get_child().get_sensitive()
                assert approved == [create.approval.plan.text()]
                assert b'Your game starts here' in snapshot(create.game.files)['index.html']
                create.try_it(create.plan_area.get_last_child().get_child_at_index(0).get_child())
                print('Press Space in Jumping Frogs, then Escape (blank project).', flush=True)
                jump(9)
            elif stage == 9 and create.tried:
                create.keep()
                jump(10)
            elif stage == 10 and len(w.catalog.projects(kept_only=True)[0]) == 1 and not create.building:
                create.select(starter)
                jump(11)
            elif stage == 11 and create.game and 'Remix' in create.game.title and not create.opening:
                create.idea('Jump with Space')
                jump(12)
            elif stage == 12 and create.plan and not create.building:
                if create.candidate:
                    assert approved == [create.approval.plan.text()] * 2
                    create.try_it(create.plan_area.get_last_child().get_child_at_index(0).get_child())
                    print('Press Space in Jumping Frogs, then Escape (starter remix).', flush=True)
                    jump(13)
                else:
                    create.make()
            elif stage == 13 and create.tried:
                create.keep()
                jump(14)
            elif stage == 14 and len(w.catalog.projects(kept_only=True)[0]) == 2 and not create.building:
                assert snapshot(starter.files) == original and len(approved) == 2
                w.stack.set_visible_child_name('play')
                jump(15)
                completion = True
                result = 0
                print('PASS: latest Learn and Play hint, credited fixture photo, settled Create worker and two previews kept; no hosted calls.', flush=True)
                if not os.environ.get('KID_GUI_HOLD'):
                    w.quit()
                return False
            return not completion
        def tick():
            try:
                return check()
            except Exception:
                import traceback
                traceback.print_exc()
                if app.get_active_window():
                    app.get_active_window().quit()
                app.quit()
                return False
        GLib.timeout_add(145, tick)
        app.run(['kid-agent-gui-fixture'])
        return result


if __name__ == '__main__':
    raise SystemExit(run())
