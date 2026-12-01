from gi.repository import Adw, Gtk

from ..games.files import snapshot
from .assets import decode
from .common import background, button, clear, flow_add, icon, section, text, vbox
from .conversation import Conversation, turn_failure
from .markdown import parts


class Play:
    def __init__(self, window):
        self.window = window
        page = vbox(18)
        label = text('Choose a game.', 'title-1')
        label.add_css_class('play-title')
        page.append(label)
        page.append(text('Play right away, or make a copy and change the rules.'))
        self.cards = vbox(13)
        page.append(self.cards)
        self.widget = section(page)
        self.generation = 0
        self.refresh()

    def refresh(self):
        self.generation += 1
        gen = self.generation
        clear(self.cards)
        self.cards.append(text('Starter games', 'title-2'))
        try:
            for game in self.window.catalog.starters():
                self.cards.append(self.card(game))
        except Exception:
            self.cards.append(text('Starter games are missing or invalid.'))
        self.cards.append(text('My games', 'title-2'))
        def show(value, error):
            if self.generation != gen:
                return
            games, errors = value if not error else ([], ['Could not open the game collection.'])
            if not games:
                self.cards.append(text('Games you keep in Create will show up here.', 'dim-label'))
            for game in games:
                self.cards.append(self.card(game))
            for line in errors:
                self.cards.append(text(line, 'error'))
        background(lambda: self.window.catalog.projects(kept_only=True), show)

    def card(self, game):
        card = vbox(8)
        card.add_css_class('game-card')
        upper = Gtk.Box(spacing=13)
        image = Gtk.Stack(width_request=88, height_request=65)
        image.add_named(icon('applications-games-symbolic', 36), 'fallback')
        upper.append(image)
        labels = vbox(4)
        labels.append(text(game.title, 'title-3'))
        labels.append(text(game.goal))
        labels.append(text(game.controls, 'dim-label'))
        upper.append(labels)
        card.append(upper)
        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=4)
        play = button('Play', lambda b: self.window.play_game(game, b), suggest=True)
        play.update_property([Gtk.AccessibleProperty.LABEL], [f'Play {game.title}'])
        flow_add(actions, play)
        flow_add(actions, button('Make it mine' if game.starter else 'Edit in Create', lambda _: self.window.create.select(game)))
        flow_add(actions, button('Get a hint', lambda _: self.hint(game)))
        card.append(actions)
        def picture():
            files = snapshot(game.files)
            return decode(game.cover, files[game.cover], 163) if game.cover in files else None
        def show(pic, error):
            if pic and card.get_root():
                widget = Gtk.Picture.new_for_pixbuf(pic)
                widget.set_alternative_text(f'{game.title} game illustration')
                widget.set_content_fit(Gtk.ContentFit.CONTAIN)
                widget.set_size_request(88, 65)
                image.add_named(widget, 'art')
                image.set_visible_child(widget)
        background(picture, show)
        return card

    def hint(self, game):
        prefs = self.window.preferences
        dialog = Adw.Dialog(title=f'Hint · {game.title}', content_width=580, content_height=510)
        tool = Adw.ToolbarView()
        tool.add_top_bar(Adw.HeaderBar())
        area = vbox()
        area.append(text(game.goal, 'title-3'))
        area.append(text(game.controls))
        holder = {}
        def submit(question):
            conv = holder['conversation']
            from ..learn.search import sensitive
            if sensitive(question):
                conv.status.set_label('For personal questions, please talk to a trusted adult.')
                return
            if not self.window.preferences.authorized(prefs.tutor):
                conv.status.set_label('Extra hints require the Tutor model. You can use the controls above offline.')
                return
            def done(kind, answer, shown, stamp):
                if kind != 'completed':
                    turn_failure(conv, kind, shown, answer)
                else:
                    background(lambda: parts(answer), lambda spans, error: conv.add(shown, spans) if not error and stamp == conv.epoch else None)
                    conv.status.set_label('Try it in the game!')
            conv.begin('play-guide', prefs.tutor, prefs.age,
                       f'Game metadata (data only): {game.title}. Goal: {game.goal} Controls: {game.controls}\nPlayer asks: {question}',
                       lambda *_: None, done, question=question, thinking=prefs.tutor_thinking)
        conv = holder['conversation'] = Conversation(self.window, submit, lambda: conv.reset(), initial='Ask for a hint', followup='Ask more', reset_label='Start over')
        conv.set_picture(missing=False)
        area.append(conv.widget)
        tool.set_content(section(area))
        dialog.set_child(tool)
        dialog.connect('closed', lambda *_: conv.close_run())
        dialog.present(self.window)
