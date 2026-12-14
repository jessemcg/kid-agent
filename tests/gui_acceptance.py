"""Local interactive acceptance: run on existing desktop with temporary app data.

Watch Learn and the first plan. Press Space or click Jump in the frog game.
In the Snake previews, check the blue apple and try W after the controls edit.
Return using Back to games in each player.
For native Trash, use KID_GUI_REAL_TRASH=1 and a private TMPDIR on the same
filesystem as HOME; this checks the trashed fixture under its temporary XDG data.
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
from kid_agent.games.catalog import GameCatalog, SNAKE_ID
from kid_agent.games.files import snapshot
from kid_agent.paths import RESOURCES
from kid_agent.settings import Preferences
from tests.local_provider import MODEL, provider

GAME = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Jumping Frogs</title>
<link rel="stylesheet" href="style.css"></head><body><main><h1>Jumping Frogs</h1>
<p id="score">Jumps: 0</p><button id="jump">Jump</button><p>Press Space or click Jump.</p></main>
<script type="module" src="game.js"></script></body></html>'''
GAME_JS = "import { update } from './score.js';\naddEventListener('keydown', e => {if(e.code==='Space'){e.preventDefault(); update();}});\ndocument.querySelector('#jump').addEventListener('click', update);"
SCORE_JS = "let n=0; export function update(){document.querySelector('#score').textContent = `Jumps: ${++n}`;}"
CSS = 'body { font: 28px system-ui; margin: 10vh 2em; color: #fff; background:#174437; }'
IDEAS = ('Paint the pond purple', 'Add a wobbly stepping stone', 'Make the frog sing at the finish')
PLAN = {'title':'Jumping Frogs', 'goal':'Jump with the frog.', 'controls':'Space or tap.', 'check':'Press Space and see Jumps: 1.',
        'changes':'Display a frog jump counter using local JavaScript modules. Keep the game offline.',
        'build_brief':'Count jumps in a local module.\n' + ('Green palette, bold text, clear controls. 🐸\n' * 310) + 'END OF HANDOFF.'}
BLUE = 'Make the apples blue'
UP = 'Use W instead of Up Arrow'
CONTROLS = 'Use W to turn up and the other arrow keys to turn left, right, and down.'
SNAKE_HTML = (RESOURCES / 'starters/snake/files/index.html').read_text()
BLUE_HTML = SNAKE_HTML.replace("fillStyle = 'red'", "fillStyle = 'blue'")
W_HTML = BLUE_HTML.replace('  // up arrow key', '  // W key').replace('e.which === 38', "e.code === 'KeyW'")


def text_content(payload):
    return payload if isinstance(payload, str) else ' '.join(x.get('text','') for x in payload)


def run():
    modules()
    from gi.repository import Adw, Gio, GLib, Gtk
    from tests.conversation_acceptance import content, descendants, picture_fixture
    from kid_agent.ui.window import App
    from kid_agent.ui.game_prompt import GamePrompt
    from kid_agent.learn import wikimedia as web
    from kid_agent.learn.turn import UNCHECKED
    from tests.wiki_fixtures import PHASE, pages, wiki
    from kid_agent.ui import common, conversation as conversation_ui, window as window_ui, learn as learn_ui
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
                user = next(text_content(m['content']) for m in reversed(messages) if m['role'] == 'user')
                return ('Here is the plan. You can change it, or choose Make this game.' if 'Jump' in user
                        else 'What should your frog do?'), []
            if 'Jump' not in text_content(tail['content']):
                return '', [('offer_choices', {'first':'Jump with Space', 'second':'Run with arrows'})]
            return '', [('offer_plan', PLAN)]
        if 'write_file' in names:
            counts['builder'] += 1
            assert names == {'list_files', 'read_file', 'write_file', 'replace_text', 'delete_file', 'set_cover', 'submit_preview'}
            user, = [text_content(m['content']) for m in messages if m['role'] == 'user']  # Fresh worker; no planner history.
            follow = 'Latest feedback (act on this):' in user
            direct = user in (BLUE, UP) or follow
            submit = next(t['function']['parameters'] for t in body['tools'] if t['function']['name'] == 'submit_preview')
            assert set(submit['properties']) == ({'title', 'goal', 'controls', 'commit_note'} if direct else {'commit_note'})
            if tail['role'] == 'tool':
                if direct:
                    if user == BLUE:
                        return 'Look for a blue apple.\n\n## Ideas to try\n- Make the apples blue\n- Add [a link](https://example.test)', []
                    idea = 'Add a route with stepping stones' if approved.count(UP) == 1 else 'Add a route with garden gates'
                    return f'Press W to turn up.\n\n## Ideas to try\n- {idea}', []
                return 'The copy is ready for your manual try.\n\n## Ideas to try\n- ' + '\n- '.join(IDEAS), []
            approved.append(user)
            if direct:
                assert body.get('reasoning_effort') == 'medium'
                if follow:
                    assert CONTROLS in user and UP in user
                    if user.endswith('Call it Garden'):
                        return '', [('submit_preview', {'title': 'Garden'})]
                    assert user.endswith('Use the old name') and 'Previous feedback: Call it Garden' in user
                    assert 'title: Garden' in user
                    return '', [('submit_preview', {'title': starter.title})]
                return '', [('write_file', {'path': 'index.html', 'text': BLUE_HTML if user == BLUE else W_HTML}),
                            ('submit_preview', {'commit_note': 'Made the apples blue'} if user == BLUE else {'controls': CONTROLS})]
            return '', [('write_file', {'path':path,'text':contents}) for path,contents in (
                ('index.html',GAME), ('style.css',CSS), ('game.js',GAME_JS), ('score.js',SCORE_JS))] + [('set_cover', {'svg': '<svg><circle cx="160" cy="120" r="90" fill="lime"/></svg>'}), ('submit_preview', {})]
        raise AssertionError('Unexpected model request')

    with ExitStack() as scope:
        home_device = Path.home().stat().st_dev
        temp = Path(scope.enter_context(TemporaryDirectory(prefix='ka-accept-')))
        source, requests = scope.enter_context(provider(replies, reasoning=True))
        scope.enter_context(patch.dict(os.environ, {k: str(temp / v) for k,v in
            [('HOME','home'), ('XDG_CONFIG_HOME','config'), ('XDG_DATA_HOME','data'), ('XDG_CACHE_HOME','cache'), ('XDG_STATE_HOME','state')]} |
            {'PI_CODING_AGENT_DIR':str(source)}))
        scope.enter_context(patch.object(web, 'api', side_effect=lambda _, p, *_a: pages(wiki(PHASE)) if p['gsrsearch'] == 'lunar phases' else pages()))
        (temp / 'home').mkdir()
        uris = []
        if os.environ.get('KID_GUI_REAL_TRASH') == '1':
            assert temp.stat().st_dev == home_device
            assert GLib.get_user_data_dir() == str(temp / 'data')
        # Intercept only the native launch; exercise the real URI construction.
        scope.enter_context(patch.object(Gio.AppInfo, 'launch_default_for_uri',
                                       side_effect=lambda uri, _: uris.append(uri) or True))
        trash_ok = Event()
        trashed = []
        def trash(path):
            if not trash_ok.is_set():
                raise OSError('Fixture Trash unavailable')
            if os.environ.get('KID_GUI_REAL_TRASH') == '1':
                common.trash_folder(path)
                trash_root = temp / 'data' / 'Trash' / 'files'
            else:
                trash_root = temp / 'fake-trash'
                trash_root.mkdir(exist_ok=True)
                path.rename(trash_root / path.name)
            trashed_project = trash_root / path.name
            assert (trashed_project / 'project.json').is_file()
            if path.name == SNAKE_ID:
                assert (trashed_project / 'UPSTREAM.txt').is_file()
                assert len(list((trashed_project / 'revisions').iterdir())) == 4
                assert all((rev / 'assets' / 'cover.png').is_file() for rev in (trashed_project / 'revisions').iterdir())
                assert (trashed_project / 'history.git' / 'refs/tags/v4').is_file()
            trashed.append(path.name)
        scope.enter_context(patch.object(window_ui, 'trash_folder', trash))
        def fixture_picture(context, seen, allowed):
            if context.lookups[0].visual_focus == 'Moon phases' and allowed():
                return picture_fixture('moon')
            return None
        scope.enter_context(patch.object(learn_ui, 'find_picture', fixture_picture))
        parse = conversation_ui.parts
        def reject_worker_markdown(answer, **kwargs):
            if answer == 'The copy is ready for your manual try.':
                raise ValueError('First-save fixture: prose rendering unavailable')
            return parse(answer, **kwargs)
        scope.enter_context(patch.object(conversation_ui, 'parts', reject_worker_markdown))
        Preferences(age=10, tutor=MODEL, planner=MODEL, builder=MODEL).save()
        app = App()
        app.set_application_id('com.mcglaw.KidAgent.GuiFixture')
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        if os.environ.get('KID_GUI_LIGHT') == '1':
            def accessible_preview(*_):
                Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
                Gtk.Settings.get_default().set_property('gtk-font-name', 'Sans 16')
            app.connect('startup', accessible_preview)
        def action(widget, label, occurrence=0):
            return [b for b in descendants(widget) if isinstance(b, Gtk.Button) and b.get_label() == label
                    and b.get_mapped()][occurrence]

        def feedback(create, change):
            dialog = create.feedback_dialog
            next(x for x in descendants(dialog) if isinstance(x, GamePrompt)).set_text(change)
            send = action(dialog, 'Send')
            send.emit('clicked')
            send.emit('clicked')
            assert create.building

        def answer_dialog(id):
            dialog = app.get_active_window().get_visible_dialog()
            assert isinstance(dialog, Adw.AlertDialog)
            label = dialog.get_response_label(id)
            response = next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == label)
            response.emit('clicked')
        stage = 0
        timing = monotonic()
        starter = None
        original = snapshot(RESOURCES / 'starters/snake/files')
        saved_frog = abandoned = saved_snake = None
        snake_before = blue_game = None
        completion = False
        def jump(next_stage):
            nonlocal stage, timing
            print(f'GUI acceptance stage {stage} passed', flush=True)
            stage = next_stage
            timing = monotonic()
        def check():
            nonlocal result, starter, saved_frog, abandoned, saved_snake, snake_before, blue_game, completion
            w = app.get_active_window()
            if not w:
                return True
            learn = w.learn.conversation
            create = w.create
            if monotonic() - timing > (140 if stage in (9, 10.12, 13, 13.6, 13.8) else 29):
                raise AssertionError((stage, learn.status.get_label(), create.conversation.status.get_label()))
            if stage == 0 and len(learn.choice_labels) == 3:
                assert counts['starters'] == 1
                assert not w.catalog.root.exists()  # startup only shows Learn
                learn.entry.set_text('Why does the Moon change shape?')
                learn.send()
                jump(1)
            elif stage == 1 and learn.references.get_visible():
                if 'Picture:' not in learn.reference_list.get_last_child().get_label():
                    return True
                thumbnail = learn.picture_area.get_first_child()
                frame = thumbnail.get_child()
                if not frame.has_css_class('conversation-photo') or not frame.get_width():
                    return True
                assert '[1]' not in content(learn)
                assert 'Lunar phase' in learn.reference_list.get_first_child().get_label()
                picture = frame.get_child().get_next_sibling()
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
            elif stage == 3.05 and w.play.actions and not learn.reset_button.get_mapped():
                starter, = w.catalog.projects(kept_only=True)[0]
                assert (starter.id, starter.title) == (SNAKE_ID, 'Snake')
                assert not any(isinstance(b, Gtk.Button) and b.get_label() in ('Get a hint', 'Make it mine')
                               for b in descendants(w.play.widget))
                w.stack.set_visible_child_name('create')
                jump(4)
            elif stage == 4 and create.conversation.entry.get_mapped():
                conv = create.conversation
                assert create.game is None and not conv.stop_button.get_visible() and not create.files_button.get_visible()
                assert create.prompt.get_label() == 'Type a game idea or paste a GitHub link'
                conv.entry.set_text('A draft that stays here')
                conv.stack.set_visible_child_name('pi')
                conv.stack.set_visible_child_name('answer')
                w.stack.set_visible_child_name('play')
                jump(4.1)
            elif stage == 4.1 and w.play.widget.get_mapped():
                w.stack.set_visible_child_name('create')
                assert create.conversation.entry.get_text() == 'A draft that stays here'
                assert not any(counts[role] for role in ('planner', 'builder'))
                assert [g.id for g in w.catalog.projects()[0]] == [starter.id]
                jump(4.2)
            elif stage == 4.2 and create.conversation.reset_button.get_mapped():
                create.conversation.reset_button.emit('clicked')
                answer_dialog('cancel')
                jump(4.3)
            elif stage == 4.3 and w.get_visible_dialog() is None:
                assert create.conversation.entry.get_text() == 'A draft that stays here'
                create.conversation.reset_button.emit('clicked')
                answer_dialog('yes')
                jump(5)
            elif stage == 5 and create.conversation.entry.get_mapped():
                assert create.game is None and not create.conversation.entry.get_text()
                create.conversation.entry.set_text('What could I make?')
                create.conversation.send_button.emit('clicked')
                assert create.conversation.stop_button.get_visible()
                jump(6)
            elif stage == 6 and create.conversation.choices.get_visible():
                conv = create.conversation
                assert conv.choice_heading.get_visible() and conv.choice_heading.get_label() == 'Pick one'
                conv.choices.get_first_child().get_child().emit('clicked')
                jump(7)
            elif stage == 7 and create.plan:
                assert not approved and w.catalog.projects()[0] == [starter] and create.game is None
                conv = create.conversation
                assert 'Here is the plan' not in content(conv) and not conv.answer_area.get_visible()
                summary = create.plan_area.get_first_child().get_first_child()
                assert summary.has_css_class('conversation-text')
                buf = summary.get_buffer()
                assert '🎯 Your goal\n' + create.plan.goal in buf.get_text(*buf.get_bounds(), True)
                details = action(create.plan_area, 'Builder details')
                details.grab_focus()
                details.emit('clicked')
                dialog = w.get_visible_dialog()
                assert dialog.get_title() == 'Builder details'
                handoff = next(view for view in descendants(dialog) if isinstance(view, Gtk.TextView))
                assert not handoff.get_editable()
                buf = handoff.get_buffer()
                assert buf.get_text(*buf.get_bounds(), True) == create.plan.worker_text()
                assert not approved and not create.approval
                dialog.close()
                assert not approved
                jump(7.1)
            elif stage == 7.1 and not create.builder_dialog:
                assert w.get_focus() is action(create.plan_area, 'Builder details')
                create.make()
                create.make()  # cannot materialize a second draft or start another worker
                jump(8)
            elif stage == 8 and w.stack.get_visible_child_name() == 'play' and not create.building:
                saved_frog, = [g for g in w.catalog.projects(kept_only=True)[0] if g.id != starter.id]
                assert w.player is None and not w.launching and not create.candidate and not create.game
                assert len(approved) == 1 and len(approved[0].encode('utf-16-le')) // 2 > 12_000
                assert create.conversation.status.get_label() == 'Jumping Frogs is saved. Press Play to try it.'
                version, = w.catalog.versions(saved_frog.id, saved_frog.revision).entries
                assert version.message == 'First playable version' and version.number == 1
                assert saved_frog.ideas == IDEAS
                assert snapshot(saved_frog.files)['index.html'] == GAME.encode()
                assert snapshot(saved_frog.files)['assets/cover.png'].startswith(b'\x89PNG')
                m = w.catalog.read(saved_frog.id)[1]
                assert 'playtest' not in m['revisions'][saved_frog.revision]
                jump(10.1)
            elif stage == 10.1 and saved_frog.id in w.play.actions and w.get_focus() is w.play.actions[saved_frog.id]:
                w.play.actions[saved_frog.id].emit('clicked')
                jump(10.11)
            elif stage == 10.11 and w.player:
                print('Play Jumping Frogs from the saved shelf card, then return.', flush=True)
                jump(10.12)
            elif stage == 10.12 and not w.player and not w.launching:
                assert w.get_focus() is w.play.actions[saved_frog.id]
                assert not w.game_busy(saved_frog.id) and counts['planner'] == 4 and counts['builder'] == 2
                snake_actions = w.play.actions[starter.id].get_parent().get_parent()
                action(snake_actions, 'Modify').emit('clicked')
                jump(11)
            elif stage == 11 and create.game == starter and not create.opening:
                conv = create.conversation
                assert create.prompt.get_label() == 'What would you like to change?'
                assert create.files_button.get_visible() and counts['planner'] == 4
                assert create.idea_group.get_mapped() and len(starter.ideas) == 3
                conv.entry.set_text('A Snake draft')
                create.files_button.emit('clicked')
                create.files_button.emit('clicked')  # One pending request, not two launches.
                jump(11.01)
            elif stage == 11.01 and uris:
                assert uris == [starter.files.as_uri()]
                assert create.conversation.entry.get_text() == 'A Snake draft'
                w.stack.set_visible_child_name('play')
                jump(11.02)
            elif stage == 11.02 and w.play.actions[starter.id].get_mapped():
                action(w.play.actions[starter.id].get_parent().get_parent(), 'Modify').emit('clicked')
                assert create.game == starter and w.get_visible_dialog() is None
                assert create.conversation.entry.get_text() == 'A Snake draft'
                w.set_preferences(Preferences(builder=MODEL, builder_thinking='medium'))
                snake_before = (starter.files.parent.parent / 'project.json').read_bytes()
                create.conversation.entry.set_text('  ' + BLUE + '  ')
                w.stack.set_visible_child_name('play')
                jump(11.03)
            elif stage == 11.03 and w.play.actions[starter.id].get_mapped():
                action(w.play.actions[starter.id].get_parent().get_parent(), 'Modify').emit('clicked')
                jump(11.04)
            elif stage == 11.04 and create.conversation.direct_button.get_mapped():
                conv = create.conversation
                assert not w.preferences.planner and counts['planner'] == 4 and counts['builder'] == 2
                assert conv.send_button.get_label() == 'Plan it'
                assert conv.entry.get_text() == '  ' + BLUE + '  '
                conv.direct_button.emit('clicked')
                conv.direct_button.emit('clicked')
                jump(12)
            elif stage == 12 and create.candidate:
                conv = create.conversation
                assert content(conv) == 'Look for a blue apple.' and not conv.choice_heading.get_visible()
                assert not create.candidate.card_changes and not create.save_button.get_sensitive()
                assert create.plan_area.get_first_child().get_first_child().get_label() == 'No Play card changes.'
                assert create.note_entry.get_text() == 'Made the apples blue'
                create.note_entry.set_text('Blue apples look great! & fun')
                assert approved[1:] == [BLUE] and counts['builder'] == 4 and counts['planner'] == 4
                assert w.catalog.projects(kept_only=True)[0] == w.catalog.projects()[0]
                assert len(w.catalog.projects()[0]) == 2
                create.save_button.emit('clicked')  # Even a forced activation can't skip the manual try.
                assert not create.publishing and (starter.files.parent.parent / 'project.json').read_bytes() == snake_before
                assert snapshot(starter.files) == original
                create.try_button.emit('clicked')
                print('Look for a blue apple in Snake, then return.', flush=True)
                jump(13)
            elif stage == 13 and create.tried:
                assert create.save_button.get_sensitive() and create.note_entry.get_text() == 'Blue apples look great! & fun'
                assert (starter.files.parent.parent / 'project.json').read_bytes() == snake_before
                create.save_button.emit('clicked')
                create.save_button.emit('clicked')
                jump(13.1)
            elif stage == 13.1 and not create.building:
                blue_game = create.game
                assert blue_game.id == starter.id and blue_game.revision != starter.revision
                assert (blue_game.title, blue_game.goal, blue_game.controls) == (starter.title, starter.goal, starter.controls)
                assert snapshot(blue_game.files) == {**original, 'index.html': BLUE_HTML.encode()}
                assert w.catalog.versions(blue_game.id, blue_game.revision).entries[0].message == 'Blue apples look great! & fun'
                create.conversation.entry.set_text(UP)
                create.conversation.direct_button.emit('clicked')
                jump(13.2)
            elif stage == 13.2 and create.candidate:
                assert not create.save_button.get_sensitive()
                assert dict(create.candidate.card_changes) == {'controls': CONTROLS}
                assert create.preview_ideas == {'look': 'Add a route with stepping stones'}
                assert not create.idea_group.get_visible()
                assert content(create.conversation) == 'Press W to turn up.'
                assert [child.get_label() for child in create.plan_area.get_first_child() if isinstance(child, Gtk.Label)][:2] == [
                    'Changes to the Play card', 'Controls: ' + CONTROLS]
                assert create.note_entry.get_text() == 'Changed the controls'
                assert w.catalog.read(starter.id)[0] == blue_game
                action(create.plan_area, 'Discard changes').emit('clicked')
                answer_dialog('cancel')
                jump(13.3)
            elif stage == 13.3 and not w.get_visible_dialog():
                assert create.candidate and not create.save_button.get_sensitive()
                action(create.plan_area, 'Discard changes').emit('clicked')
                answer_dialog('yes')
                jump(13.4)
            elif stage == 13.4 and not w.get_visible_dialog():
                conv = create.conversation
                assert create.candidate is None and not create.preview_ideas and conv.entry.get_text() == UP
                assert conv.direct_button.get_mapped() and conv.send_button.get_label() == 'Plan it'
                assert w.catalog.read(starter.id)[0] == blue_game
                conv.direct_button.emit('clicked')
                jump(13.5)
            elif stage == 13.5 and create.candidate:
                assert dict(create.candidate.card_changes) == {'controls': CONTROLS}
                assert not create.save_button.get_sensitive()
                action(create.plan_area, 'Ask for changes').emit('clicked')
                jump(13.52)
            elif stage == 13.52 and create.feedback_dialog.get_mapped():
                feedback(create, 'Call it Garden')
                jump(13.55)
            elif stage == 13.55 and not create.building and not create.feedback_dialog:
                assert dict(create.candidate.card_changes) == {'controls': CONTROLS, 'title': 'Garden'}
                create.try_button.emit('clicked')
                print('Try W to turn up in Garden, then return.', flush=True)
                jump(13.6)
            elif stage == 13.6 and create.tried:
                action(create.plan_area, 'Ask for changes').emit('clicked')
                jump(13.65)
            elif stage == 13.65 and create.feedback_dialog.get_mapped():
                feedback(create, 'Use the old name')
                jump(13.7)
            elif stage == 13.7 and not create.building and not create.feedback_dialog:
                assert not create.tried and not create.save_button.get_sensitive()
                assert dict(create.candidate.card_changes) == {'controls': CONTROLS}
                create.try_button.emit('clicked')
                print('Try W again in Snake, then return.', flush=True)
                jump(13.8)
            elif stage == 13.8 and create.tried:
                assert w.catalog.read(starter.id)[0] == blue_game
                create.save_button.emit('clicked')
                jump(14)
            elif stage == 14 and not create.building:
                saved_snake = create.game
                assert saved_snake.id == starter.id and saved_snake.revision != blue_game.revision
                assert (saved_snake.title, saved_snake.goal, saved_snake.controls) == (starter.title, starter.goal, CONTROLS)
                assert snapshot(starter.files) == snapshot(RESOURCES / 'starters/snake/files') == original
                assert snapshot(blue_game.files)['index.html'] == BLUE_HTML.encode()
                assert snapshot(saved_snake.files)['index.html'] == W_HTML.encode()
                assert approved[1:4] == [BLUE, UP, UP] and len(approved) == 6 and len(w.catalog.projects()[0]) == 2
                data = w.catalog.read(starter.id)[1]
                revisions = data['revisions']
                assert revisions[blue_game.revision]['parent'] == starter.revision
                assert revisions[saved_snake.revision]['parent'] == blue_game.revision
                assert len(revisions) == 3 and data['provenance']['starter'] == 'snake'
                for rev in (blue_game.revision, saved_snake.revision):
                    assert len(revisions[rev]['approved_change']) == 64 and 'approved_plan' not in revisions[rev]
                manifest = (starter.files.parent.parent / 'project.json').read_text()
                assert BLUE not in manifest and UP not in manifest
                assert 'stepping stones' not in manifest and 'Add a route with garden gates' in saved_snake.ideas
                assert data['ideas']['revision'] == saved_snake.revision
                create.conversation.entry.set_text('Keep this until Trash succeeds')
                create.history_popover.popup()
                jump(14.1)
            elif stage == 14.1 and (rows := next((x for x in descendants(create.history_panel) if isinstance(x, Gtk.ListBox)), None)):
                assert 'Using now' in rows.get_row_at_index(0).get_child().get_child().get_label()
                rows.get_row_at_index(1).get_child().set_active(True)
                assert w.catalog.read(starter.id)[0] == saved_snake
                action(create.history_panel, 'Bring back version 2').emit('clicked')
                answer_dialog('yes')
                jump(14.2)
            elif stage == 14.2 and not create.publishing and create.game != saved_snake:
                saved_snake = create.game
                assert snapshot(saved_snake.files) == snapshot(blue_game.files)
                assert saved_snake.controls == starter.controls and create.conversation.entry.get_text() == 'Keep this until Trash succeeds'
                assert w.catalog.versions(saved_snake.id, saved_snake.revision).entries[0].message == 'Brought back version 2'
                w.stack.set_visible_child_name('play')
                jump(15)
            elif stage == 15 and len(w.play.actions) == 2 and w.play.actions[starter.id].get_mapped():
                delete = action(w.play.actions[starter.id].get_parent().get_parent(), 'Delete…')
                delete.emit('clicked')
                dialog = w.get_visible_dialog()
                assert saved_snake.title in dialog.get_heading() and 'unfinished idea' in dialog.get_body()
                assert dialog.get_default_response() == dialog.get_close_response() == 'cancel'
                assert dialog.get_response_label('cancel') == 'Keep game'
                answer_dialog('cancel')
                jump(16)
            elif stage == 16 and not w.get_visible_dialog():
                assert create.game == saved_snake and w.get_focus().get_label() == 'Delete…'
                assert create.conversation.entry.get_text() == 'Keep this until Trash succeeds'
                action(w.play.actions[starter.id].get_parent().get_parent(), 'Delete…').emit('clicked')
                answer_dialog('yes')
                jump(17)
            elif stage == 17 and (dialog := w.get_visible_dialog()) and not w.game_busy(starter.id):
                assert 'Trash' in dialog.get_heading() and not trashed
                assert create.game == saved_snake and saved_snake.files.is_dir()
                assert create.conversation.entry.get_text() == 'Keep this until Trash succeeds'
                answer_dialog('ok')
                trash_ok.set()
                jump(18)
            elif stage == 18 and not w.get_visible_dialog():
                action(w.play.actions[starter.id].get_parent().get_parent(), 'Delete…').emit('clicked')
                answer_dialog('yes')
                jump(19)
            elif stage == 19 and set(w.play.actions) == {saved_frog.id}:
                assert create.game is None and not create.conversation.entry.get_text() and not saved_snake.files.exists()
                assert w.get_focus() is w.play.actions[saved_frog.id]
                action(w.play.actions[saved_frog.id].get_parent().get_parent(), 'Delete…').emit('clicked')
                answer_dialog('yes')
                jump(20)
            elif stage == 20 and not w.play.actions:
                assert w.get_focus() is action(w.play.widget, 'Create a game')
                assert not GameCatalog(w.catalog.root).projects()[0]
                w.get_focus().emit('clicked')
                abandoned = w.catalog.create('Unfinished turtle')
                w.play.refresh()
                create.conversation.entry.set_text('This other idea must stay')
                w.stack.set_visible_child_name('play')
                jump(21)
            elif stage == 21 and abandoned.id in w.play.actions:
                assert w.play.actions[abandoned.id].get_label() == 'Continue'
                action(w.play.widget, 'Delete…').emit('clicked')
                assert abandoned.title in w.get_visible_dialog().get_heading()
                answer_dialog('yes')
                jump(22)
            elif stage == 22 and abandoned.id in trashed and not w.game_busy(abandoned.id):
                if w.play.actions:
                    return True  # Library refresh is asynchronous.
                assert not w.catalog.projects()[0]
                assert create.conversation.entry.get_text() == 'This other idea must stay'
                assert counts['planner'] == 4 and counts['builder'] == 12
                assert len(uris) == 1
                jump(23)
                completion = True
                result = 0
                print('PASS: Learn, new game, direct edits, isolated Try, Git commits, Time machine, Files and Trash.', flush=True)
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
