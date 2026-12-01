from gi.repository import Gtk

from ..learn.pictures import fetch
from ..learn.search import sensitive
from ..learn.turn import Evidence
from .common import background, button, flow_add, section, text, vbox
from .conversation import Conversation, turn_failure
from .markdown import parts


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
        self.conversation = Conversation(window, self.submit, self.reset, initial='Ask a question', followup='Ask more', reset_label='New question')
        page.append(self.conversation.widget)
        self.widget = section(page)
        self.evidence = None
        self.prefs = None
        self.local_generation = 0

    def reset(self):
        self.local_generation += 1
        self.conversation.reset()
        self.evidence = self.prefs = None
        self.examples.set_visible(True)

    def submit(self, question):
        conv = self.conversation
        if sensitive(question):
            conv.entry.set_text('')
            conv.add('', [('That sounds personal or sensitive. Please ask a trusted adult who can help. This question was not sent online.\n\n', ())])
            return
        prefs = self.prefs or self.window.preferences
        if not self.window.preferences.online or not prefs.authorized(prefs.tutor):
            conv.status.set_label('Questions need an eligible Tutor model enabled in Parent settings. Play works without the internet.')
            return
        self.prefs = prefs
        self.local_generation += 1
        sequence = self.local_generation
        self.examples.set_visible(False)
        self.evidence = evidence = Evidence(prefs.tavily and self.window.preferences.tavily, question)
        conv.set_picture(missing=False)

        def done(kind, answer, shown, stamp):
            if kind != 'completed':
                turn_failure(conv, kind, shown, answer)
                conv.set_picture()
                return
            conv.locked = True
            conv.update()
            conv.status.set_label('Putting the answer together…')
            def prepare():
                rendered = parts(answer, {s['id'] for s in evidence.sources})
                # A single explicit topic match can supply a picture when the model
                # skips the optional tool. Never pick from unrelated or ambiguous hits.
                from ..learn.pictures import matches
                relevant = matches(question, evidence.index)
                selected = evidence.picture or (relevant[0] if len(relevant) == 1 else None)
                try:
                    pic = fetch(selected) if selected else None
                except Exception:
                    pic = None
                return rendered, selected, pic
            def display(result, error):
                if stamp != conv.epoch or sequence != self.local_generation:
                    return
                conv.locked = False
                conv.update()
                if error:
                    turn_failure(conv, 'failed', shown, None)
                    return
                rendered, selected, pic = result
                conv.add(shown, rendered)
                if evidence.sources:
                    conv.add('', [('Sources returned for this answer\n', ('heading',))] + [
                        (f"[{s['id']}] {s['title']} — {s['url']}\n", ()) for s in evidence.sources] + [('\n', ())])
                conv.set_picture(selected if pic else None, pic)
                conv.status.set_label(evidence.state)
                if not evidence.sources and prefs.tavily:
                    conv.set_choices(())
                    def retry(_):
                        conv.entry.set_text(shown)
                        self.submit(shown)
                    retry_button = button('Retry this question', retry)
                    flow_add(conv.choices, retry_button)
                    conv.choices.set_visible(True)
            background(prepare, display)
        conv.begin('learn-tutor', prefs.tutor, prefs.age, question, evidence.call, done,
                   question=question, thinking=prefs.tutor_thinking)
