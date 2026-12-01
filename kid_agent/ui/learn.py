from collections import deque
from dataclasses import dataclass
from threading import Event

from ..learn.pictures import fetch, matches
from ..learn.search import sensitive
from ..learn.starters import generate
from ..learn.suggestions import fill_starters, split_followups, themed_starters
from ..learn.turn import Evidence
from .common import background
from .conversation import Conversation

OFFLINE = 'Questions need an eligible Tutor model enabled in Parent settings. Play works offline.'


def starter_key(prefs):
    return prefs.tutor, prefs.age, prefs.authorized(prefs.tutor)


@dataclass(eq=False, frozen=True)
class StarterJob:
    generation: int
    cancel: Event
    settings: tuple
    themes: tuple
    fallback: tuple
    recent: tuple


class Learn:
    def __init__(self, window):
        self.window = window
        self.conversation = Conversation(window, self.submit, self.reset, initial='Ask', followup='Ask',
                                         reset_label='Reset', explore=True)
        self.widget = self.conversation.widget
        self.widget.connect('map', self._first_showing)
        self.prefs = None
        self.started = False
        self.rotation = self.generation = 0
        self.recent = deque(maxlen=12)
        self.wanted = self.running = None

    def _first_showing(self, *_):
        if not self.started:
            self._find_starters()

    def _theme_set(self, *, unrelated_to=''):
        themes, fallback = themed_starters(self.rotation, unrelated_to=unrelated_to)
        self.rotation += 1
        return themes, fallback

    def _find_starters(self):
        self.started = True
        settings = starter_key(self.window.preferences)
        themes, fallback = self._theme_set()
        if not settings[2]:
            self._publish_starters((), fallback)
            return
        self.wanted = StarterJob(self.generation, Event(), settings, themes, fallback, tuple(self.recent))
        self.conversation.finding.set_visible(True)
        self._dispatch_starters()

    def _dispatch_starters(self):
        job = self.wanted
        if not job or self.running:
            return
        self.running = job
        model, age, _ = job.settings

        def authorized():
            # Worker and Bridge may read this immutable snapshot; no GTK calls here.
            return starter_key(self.window.preferences) == job.settings

        def complete(value, error):
            self.running = None
            if job is self.wanted and job.generation == self.generation:
                self.wanted = None
                if not self.conversation.closed:
                    self._publish_starters(value if not error and authorized() else (), job.fallback)
            self._dispatch_starters()  # only after the old process has been reaped

        background(lambda: generate(model, age, job.themes, job.recent, job.cancel, authorized), complete)

    def _invalidate_starters(self):
        self.generation += 1
        if self.wanted:
            self.wanted.cancel.set()
            self.wanted = None
        self.conversation.finding.set_visible(False)

    def _publish_starters(self, offered, fallback):
        choices = fill_starters(offered, fallback, self.recent)
        self.recent.extend(choices)
        self.conversation.finding.set_visible(False)
        self.conversation.set_choices(choices)

    def preferences_changed(self, old):
        if starter_key(old) != starter_key(self.window.preferences):
            pending = self.wanted
            self._invalidate_starters()
            # Only first showing and Reset authorize a new automatic request.
            if pending:
                self._publish_starters((), pending.fallback)

    def reset(self):
        conv = self.conversation
        if conv.closed or (self.wanted and not (conv.entry.get_text() or conv.displayed or conv.busy)):
            return  # repeat Reset on an already empty, loading screen
        self._invalidate_starters()
        conv.reset()
        self.prefs = None
        self._find_starters()

    def close(self):
        self._invalidate_starters()
        self.conversation.close()

    def submit(self, question, *, from_choice=False):
        conv = self.conversation
        if not question or conv.busy or conv.closed or conv.locked:
            return
        if sensitive(question):
            self._invalidate_starters()
            _, fallback = self._theme_set(unrelated_to=question)
            choices = fill_starters((), fallback, (*conv.choice_labels, *self.recent))
            self.recent.extend(choices)
            conv.show_local('That sounds personal or sensitive. Please ask a trusted adult who can help. This question was not sent online.',
                            choices=choices, from_choice=from_choice)
            return
        prefs = self.prefs or self.window.preferences

        def authorized():
            return self.window.preferences.authorized(prefs.tutor)

        if not authorized():
            conv.status.set_label(OFFLINE)
            return
        # The click is accepted synchronously; nothing async can accept it twice.
        turn = conv.start(question, from_choice=from_choice)
        pending = self.wanted
        self._invalidate_starters()
        if pending and not conv.choice_labels:
            self._publish_starters((), pending.fallback)
        previous = conv.choice_labels
        self.prefs = prefs
        evidence = Evidence(prefs.tavily and self.window.preferences.tavily, question)

        def done(turn, answer):
            # A single explicit topic match can supply a picture if Pi skips the tool.
            relevant = matches(question, evidence.index)
            selected = evidence.picture or (relevant[0] if len(relevant) == 1 else None)

            def ready():
                if selected:
                    background(lambda: fetch(selected),
                               lambda pixbuf, error: conv.show_picture(turn, selected, pixbuf if not error else None))

            conv.render(turn, answer, sources=tuple(evidence.sources), status=evidence.state, on_ready=ready,
                        photo='Looking for a picture…' if selected else None,
                        prepare_answer=lambda markdown: split_followups(markdown, question, previous))

        conv.launch(turn, 'learn-tutor', prefs.tutor, prefs.age, question, evidence.call, done,
                    thinking=prefs.tutor_thinking, authorize=authorized)
