from dataclasses import asdict, dataclass, fields
import os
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
    games_folder: str = ''
    games_identity: str = ''
    remember_create_desktop: bool = False

    def __post_init__(self):
        if type(self.remember_create_desktop) is not bool:
            raise ValueError('Remember desktop permission must be on or off.')
        if type(self.age) is not int or not 8 <= self.age <= 12:
            raise ValueError('Choose an age from 8 to 12.')
        for selection in (self.tutor, self.planner, self.builder):
            if not isinstance(selection, str) or len(selection) > 240 or (selection and not MODEL.fullmatch(selection)):
                raise ValueError('Invalid model ID.')
        if any(level not in THINKING_LEVELS for level in (self.tutor_thinking, self.planner_thinking, self.builder_thinking)):
            raise ValueError('Invalid reasoning effort.')
        if self.learn_voice not in VOICES:
            raise ValueError('Invalid read-aloud voice.')
        if (not isinstance(self.games_folder, str) or not isinstance(self.games_identity, str)
                or bool(self.games_folder) != bool(self.games_identity)
                or self.games_folder and (not os.path.isabs(self.games_folder) or '\0' in self.games_folder
                                          or not re.fullmatch(r'[0-9a-f]{32}', self.games_identity))):
            raise ValueError('Invalid saved Games folder or library identity.')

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
        from ._model_store import Store
        with Store(path) as store, store.lock():
            try:
                manifest(path)  # An unknown schema may also have appeared after opening the dialog.
            except FileNotFoundError:
                pass
            values = asdict(self)
            if not self.games_folder:
                del values['games_folder'], values['games_identity']
            atomic(path, encode({'schema': 1, **values}))
