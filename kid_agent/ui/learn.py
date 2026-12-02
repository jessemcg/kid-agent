from collections import deque
from dataclasses import dataclass
from threading import Event

from ..learn.pictures import PictureContext, find_picture
from ..learn.search import sensitive, words
from ..learn.starters import generate
from ..learn.suggestions import StarterRotation, fill_starters, split_followups
from ..learn.turn import Evidence, UNCHECKED
from .common import background, view_title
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
                                         reset_label='Reset', page_title=view_title('learn'), explore=True)
        self.widget = self.conversation.widget
        self.widget.connect('map', self._first_showing)
        self.prefs = None
        self.started = False
        self.rotation = StarterRotation()
        self.generation = 0
        self.recent = deque(maxlen=12)
        self.seen_pictures = set()
        self.picture_cancel = None
        self.article_generation = self.picture_generation = 0
        self.wanted = self.running = None

    def _first_showing(self, *_):
        if not self.started:
            self._find_starters()

    def _find_starters(self):
        self.started = True
        settings = starter_key(self.window.preferences)
        themes, fallback = self.rotation.draw()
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
        current = self.window.preferences
        if not current.pictures:
            self.conversation.clear_picture()
        tutor_revoked = self.prefs and not current.authorized(self.prefs.tutor)
        if not current.pictures or tutor_revoked:
            self.picture_generation += 1
            self._cancel_picture()
        if not current.articles or tutor_revoked:
            self.article_generation += 1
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
        self._cancel_picture()
        self._find_starters()

    def close(self):
        self._invalidate_starters()
        self._cancel_picture()
        self.conversation.close()

    def _cancel_picture(self):
        if self.picture_cancel:
            self.picture_cancel.set()
            self.picture_cancel = None

    def _picture_after_answer(self, turn, context, permitted):
        conv = self.conversation
        cancel = Event()

        def allowed():
            # Read only state here; this is called from the image worker too.
            return not cancel.is_set() and permitted() and not conv.closed and conv.displayed is turn and not conv.busy

        if not allowed():
            return
        self.picture_cancel = cancel
        seen = frozenset(self.seen_pictures)

        def complete(picture, error):
            if self.picture_cancel is cancel:
                self.picture_cancel = None
            if not error and picture and allowed() and self.seen_pictures.isdisjoint(picture.identities):
                def seen_now():
                    if conv.displayed is turn and not conv.closed and permitted():
                        self.seen_pictures.update(picture.identities)
                conv.show_picture(turn, picture.metadata, picture.pixbuf, on_display=seen_now)

        background(lambda: find_picture(context, seen, allowed), complete)

    def submit(self, question, *, from_choice=False):
        conv = self.conversation
        if not question or conv.busy or conv.closed or conv.locked:
            return
        if sensitive(question):
            self._cancel_picture()
            self._invalidate_starters()
            fallback = self.rotation.unrelated(question)
            choices = fill_starters((), fallback, (*conv.choice_labels, *self.recent))
            self.recent.extend(choices)
            conv.show_local('That sounds personal or sensitive. Please ask a trusted adult who can help. This question was not sent online.',
                            choices=choices, from_choice=from_choice)
            return
        initial = self.window.preferences
        prefs = self.prefs or initial

        def authorized():
            return self.window.preferences.authorized(prefs.tutor)

        if not authorized():
            conv.status.set_label(OFFLINE)
            return
        # The click is accepted synchronously; nothing async can accept it twice.
        self._cancel_picture()
        turn = conv.start(question, from_choice=from_choice)
        pending = self.wanted
        self._invalidate_starters()
        if pending and not conv.choice_labels:
            self._publish_starters((), pending.fallback)
        previous = conv.choice_labels
        self.prefs = prefs
        article_generation, picture_generation = self.article_generation, self.picture_generation

        def read_articles():
            return (initial.articles and article_generation == self.article_generation and authorized()
                    and self.window.preferences.articles and conv.active is turn)

        def show_pictures():
            return (initial.pictures and picture_generation == self.picture_generation and authorized()
                    and self.window.preferences.pictures)

        evidence = Evidence(read_articles, question)

        def picture_job(body):
            if show_pictures() and evidence.lookups and not evidence.throttled:
                context = PictureContext(tuple(article for _, article in evidence.articles.values()),
                                         tuple(evidence.lookups), words(body))
                return lambda: self._picture_after_answer(turn, context, show_pictures)
            return None

        def done(turn, answer):
            conv.render(turn, answer, sources=lambda: evidence.sources if read_articles() else (), unchecked_note=UNCHECKED,
                        picture_job=picture_job, prepare_answer=lambda markdown: split_followups(markdown, question, previous))

        conv.launch(turn, 'learn-tutor', prefs.tutor, prefs.age, question, evidence.call, done,
                    thinking=prefs.tutor_thinking, authorize=authorized)
