from gi.repository import Gtk, Pango

from .assets import thumbnail
from .common import background, button, clear, flow_add, section, text, vbox, view_title


class Play:
    def __init__(self, window):
        self.window = window
        page = vbox(18)
        page.append(view_title('play'))
        self.cards = vbox(13)
        page.append(self.cards)
        self.widget = section(page)
        self.generation = 0
        self.actions = {}

    def refresh_if_loaded(self):
        if self.generation:
            self.refresh()

    def refresh(self, *, deleted=None):
        self.generation += 1
        gen = self.generation
        index = list(self.actions).index(deleted) if deleted in self.actions else 0

        def show(value, error):
            if self.generation != gen or self.window.closing:
                return
            games, errors = value if not error else ([], ['Could not open the game collection.'])
            clear(self.cards)
            self.actions = {}
            if not games:
                self.cards.append(text('Games you save in Create will show up here.', 'dim-label'))
                create = button('Create a game', lambda _: self.window.create.select(None), suggest=True)
                create.set_halign(Gtk.Align.START)
                self.cards.append(create)
                focus = create
            else:
                for game in games:
                    self.cards.append(self.card(game))
                focus = self.actions[games[min(index, len(games) - 1)].id]
            for line in errors:
                self.cards.append(text(line, 'error'))
            if deleted is not None and focus.get_mapped():
                focus.grab_focus()

        background(self.window.catalog.projects, show)

    def card(self, game):
        card = vbox(8)
        card.add_css_class('game-card')
        upper = Gtk.Box(spacing=13)
        upper.append(thumbnail(game, 88, 65))
        labels = vbox(4)
        for value, style in ((game.title, 'title-3'), (game.goal, None), (game.controls, 'dim-label')):
            label = text(value, style)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            labels.append(label)
        if not game.kept:
            labels.append(text('Unfinished', 'dim-label'))
        upper.append(labels)
        card.append(upper)
        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=4)
        modify = button('Modify' if game.kept else 'Continue', lambda _: self.window.create.select(game), suggest=not game.kept)
        choices = []
        if game.kept:
            choices.append((button('Play', lambda b: self.window.play_game(game, b), suggest=True), 'Play'))
        choices.append((modify, modify.get_label()))
        delete = button('Delete…', lambda b: self.window.delete_game(game, b))
        delete.add_css_class('flat')
        for action, verb in [*choices, (delete, 'Delete')]:
            action.update_property([Gtk.AccessibleProperty.LABEL], [f'{verb} {game.title}'])
            flow_add(actions, action)
        self.actions[game.id] = choices[0][0]
        card.append(actions)
        return card
