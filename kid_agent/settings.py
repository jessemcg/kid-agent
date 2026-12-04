from dataclasses import asdict, dataclass, fields
import re
from .learn.speech import DEFAULT_VOICE, VOICES
from .paths import atomic, config, encode, manifest, private_dir

MODEL = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\Z')
THINKING_LEVELS = ('off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')


@dataclass(frozen=True)
class Preferences:
    age: int = 10
    tutor: str = ''
    planner: str = ''
    builder: str = ''
    tutor_thinking: str = 'off'
    planner_thinking: str = 'off'
    builder_thinking: str = 'off'
    learn_voice: str = DEFAULT_VOICE

    def __post_init__(self):
        if type(self.age) is not int or not 8 <= self.age <= 12:
            raise ValueError('Choose an age from 8 to 12.')
        for selection in (self.tutor, self.planner, self.builder):
            if not isinstance(selection, str) or len(selection) > 240 or (selection and not MODEL.fullmatch(selection)):
                raise ValueError('Invalid model ID.')
        if any(level not in THINKING_LEVELS for level in (self.tutor_thinking, self.planner_thinking, self.builder_thinking)):
            raise ValueError('Invalid reasoning effort.')
        if self.learn_voice not in VOICES:
            raise ValueError('Invalid read-aloud voice.')

    def authorized(self, model):
        return bool(model and model in (self.tutor, self.planner, self.builder))

    @classmethod
    def load(cls):
        try:
            value = manifest(config() / 'settings.json')
        except FileNotFoundError:
            return cls()
        if value.get('learn_voice') not in VOICES:
            value.pop('learn_voice', None)  # Normalize in memory; only Save writes settings.
        return cls(**{f.name: value[f.name] for f in fields(cls) if f.name in value})

    def save(self):
        path = private_dir(config()) / 'settings.json'
        try:
            manifest(path)  # An unknown schema may also have appeared after opening the dialog.
        except FileNotFoundError:
            pass
        atomic(path, encode({'schema': 1, **asdict(self)}))
