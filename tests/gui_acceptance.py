"""Local interactive acceptance: run on existing desktop with temporary app data.

Watch Learn and the first plan. Press Space then Escape in each game preview.
No hosted model or search calls; one public NASA image is optionally loaded.
"""
from collections import Counter
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory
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
    from gi.repository import Adw, GLib, Gtk
    from kid_agent.ui.window import App
    from kid_agent.learn.turn import Evidence
    from kid_agent.ui import learn as learn_ui
    counts = Counter()
    approved = []
    result = 1
    def replies(body, seq):
        names = {t['function']['name'] for t in body.get('tools', [])}
        messages = body['messages']
        tail = messages[-1]
        if 'search_topic' in names:
            counts['learn'] += 1
            if counts['learn'] == 1:
                return '', [('search_topic', {'query':'lunar phases'}), ('picture_options', {'query':'Moon'})]
            if counts['learn'] == 2:
                return '', [('choose_picture', {'id':'moon'})]
            if counts['learn'] == 3:
                return '# Moon phases\n**Sunlight** lights half the Moon at a time [1]. What might a full Moon look like?', []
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
        return 'Unknown role', []

    with ExitStack() as scope:
        temp = Path(scope.enter_context(TemporaryDirectory(prefix='ka-accept-')))
        source, requests = scope.enter_context(provider(replies))
        scope.enter_context(patch.dict(os.environ, {k: str(temp / v) for k,v in
            [('XDG_CONFIG_HOME','config'), ('XDG_DATA_HOME','data'), ('XDG_CACHE_HOME','cache'), ('XDG_STATE_HOME','state')]} |
            {'PI_CODING_AGENT_DIR':str(source)}))
        scope.enter_context(patch.object(learn_ui, 'Evidence', lambda enabled, question: Evidence(enabled, question, lambda query: [
            {'title':'NASA: the Moon', 'url':'https://science.nasa.gov/moon/', 'snippet':'Sunlight lights half the Moon.'}])))
        Preferences(age=10, online=True, tavily=True, tutor=MODEL, planner=MODEL, builder=MODEL, eligible_models=(MODEL,)).save()
        app = App()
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
            def content(conv):
                buf = conv.answer.get_buffer()
                return buf.get_text(*buf.get_bounds(), False)
            if stage == 0:
                starter = next(w.catalog.starters())
                original = snapshot(starter.files)
                learn.entry.set_text('Why does the Moon change shape?')
                learn.send()
                jump(1)
            elif stage == 1 and 'Sources returned' in content(learn):
                assert '[1] NASA: the Moon' in content(learn)
                assert learn.picture_area.get_first_child() is not None
                assert isinstance(learn.picture_area.get_first_child(), Adw.Clamp), 'reviewed Moon image not displayed'
                learn.entry.set_text('Only a draft')
                initial_pid = learn.pid
                learn.stack.set_visible_child_name('pi')
                assert not learn.terminal.get_input_enabled()
                learn.stack.set_visible_child_name('answer')
                assert learn.entry.get_text() == 'Only a draft' and learn.pid == initial_pid and counts['learn'] == 3
                learn.entry.set_text('What about a full Moon?')
                learn.send()
                jump(2)
            elif stage == 2 and 'What else might you notice?' in content(learn):
                assert '[9]' not in content(learn)
                w.learn.reset()
                assert 'Moon phases' not in content(learn) and not learn.picture_area.get_visible() and learn.pid is None
                # Inject an unavailable image once, while leaving the real TUI active.
                def fail(_): raise OSError('fixture picture unavailable')
                scope.enter_context(patch.object(learn_ui, 'fetch', fail))
                learn.entry.set_text('Why is Mars red?')
                learn.send()
                jump(3)
            elif stage == 3 and 'What else might you notice?' in content(learn):
                assert learn.picture_area.get_first_child().get_label() == 'No suitable picture found'
                w.learn.reset()
                w.settings()
                jump(4)
            elif stage == 4 and not w.dialog_settings.updating and MODEL in w.dialog_settings.models:
                w.dialog_settings.dialog.close()
                create.select(None)
                jump(5)
            elif stage == 5 and create.game and not create.opening:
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
            elif stage == 8 and create.candidate:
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
                print('PASS: two manual previews kept, starter intact, credited Learn image then picture failure; no cloud prompts/search.', flush=True)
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
                app.quit()
                return False
        GLib.timeout_add(145, tick)
        app.run(['kid-agent-gui-fixture'])
        return result


if __name__ == '__main__':
    raise SystemExit(run())
