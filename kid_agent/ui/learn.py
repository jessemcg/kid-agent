from gi.repository import Gtk

from ..learn.pictures import fetch, matches
from ..learn.search import sensitive
from ..learn.turn import Evidence
from .common import background, button, flow_add, text, vbox
from .conversation import Conversation


class Learn:
    def __init__(self, window):
        self.window = window
        page = vbox(15)
        title = text('What are you curious about?', 'title-1')
        title.add_css_class('learn-title')
        page.append(title)
        page.append(text('Ask a question about the world. Let’s find out together.'))
        self.examples = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=5)
        for value in ('Why does the Moon change shape?', 'Why is Mars red?', 'How do jellyfish move?'):
            flow_add(self.examples, button(value, lambda _, prompt=value: (self.conversation.entry.set_text(prompt), self.conversation.entry.grab_focus())))
        page.append(self.examples)
        self.conversation = Conversation(window, self.submit, self.reset, initial='Ask a question',
                                         followup='Ask more', reset_label='New question', heading=page)
        self.widget = self.conversation.widget
        self.prefs = None

    def reset(self):
        self.conversation.reset()
        self.prefs = None
        self.examples.set_visible(True)

    def submit(self, question):
        conv = self.conversation
        if conv.busy or conv.closed:
            return
        if sensitive(question):
            self.examples.set_visible(False)
            conv.show_local('That sounds personal or sensitive. Please ask a trusted adult who can help. This question was not sent online.')
            return
        prefs = self.prefs or self.window.preferences
        if not self.window.preferences.authorized(prefs.tutor):
            conv.status.set_label('Questions need an eligible Tutor model enabled in Parent settings. Play works without the internet.')
            return
        self.prefs = prefs
        evidence = Evidence(prefs.tavily and self.window.preferences.tavily, question)
        turn = conv.start(question)
        self.examples.set_visible(False)

        def done(turn, answer):
            # A single explicit topic match can supply a picture if Pi skips the tool.
            relevant = matches(question, evidence.index)
            selected = evidence.picture or (relevant[0] if len(relevant) == 1 else None)

            def ready():
                if selected:
                    background(lambda: fetch(selected),
                               lambda pixbuf, error: conv.show_picture(turn, selected if not error else None, pixbuf))
                if not evidence.sources and evidence.allowed:
                    def retry(_):
                        if turn is conv.displayed and not conv.busy:
                            conv.entry.set_text(question)
                            conv.send()
                    flow_add(conv.choices, button('Retry this question', retry))
                    conv.choices.set_visible(True)

            conv.render(turn, answer, sources=tuple(evidence.sources), status=evidence.state, on_ready=ready,
                        photo='Looking for a picture…' if selected else 'No suitable picture found')

        conv.launch(turn, 'learn-tutor', prefs.tutor, prefs.age, question, evidence.call, done,
                    thinking=prefs.tutor_thinking)
