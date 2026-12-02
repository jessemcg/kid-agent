from dataclasses import asdict, dataclass
import re
from .paths import atomic, config, encode, manifest, private_dir

MODEL = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\Z')
THINKING_LEVELS = ('off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
WIKIPEDIA_MODES = ('off', 'articles', 'articles-and-pictures')


@dataclass(frozen=True)
class Preferences:
    age: int = 10
    online: bool = False
    tutor: str = ''
    planner: str = ''
    builder: str = ''
    eligible_models: tuple[str, ...] = ()
    tutor_thinking: str = 'off'
    planner_thinking: str = 'off'
    builder_thinking: str = 'off'
    wikipedia: str = 'off'

    def __post_init__(self):
        if type(self.age) is not int or not 8 <= self.age <= 12:
            raise ValueError('Choose an age from 8 to 12.')
        if type(self.online) is not bool or self.wikipedia not in WIKIPEDIA_MODES:
            raise ValueError('Invalid online setting.')
        for selection in (self.tutor, self.planner, self.builder, *self.eligible_models):
            if not isinstance(selection, str) or len(selection) > 240 or (selection and not MODEL.fullmatch(selection)):
                raise ValueError('Invalid model ID.')
        if any(level not in THINKING_LEVELS for level in (self.tutor_thinking, self.planner_thinking, self.builder_thinking)):
            raise ValueError('Invalid reasoning effort.')
        if self.online:
            selected = {self.tutor, self.planner, self.builder} - {''}
            if not selected:
                raise ValueError('Choose at least one Pi model, or turn off “Allow selected model services”.')
            if not selected.issubset(self.eligible_models):
                raise ValueError('Verify the selected accounts in Online features, or turn off “Allow selected model services”.')

    @property
    def articles(self):
        return self.wikipedia != 'off'

    @property
    def pictures(self):
        return self.wikipedia == 'articles-and-pictures'

    def authorized(self, model):
        return bool(self.online and model and model in self.eligible_models)

    @classmethod
    def load(cls):
        try:
            value = manifest(config() / 'settings.json')
        except FileNotFoundError:
            return cls()
        value.pop('schema')
        for retired in ('tavily', 'tavily_pictures', 'web_pictures', 'brave_pictures'):
            value.pop(retired, None)  # Other providers' consent never enables Wikimedia.
        models = value.pop('eligible_models', [])
        if not isinstance(models, list) or len(models) > 3:
            raise ValueError('Invalid model eligibility settings.')
        return cls(**value, eligible_models=tuple(models))

    def save(self):
        path = private_dir(config()) / 'settings.json'
        try:
            manifest(path)  # An unknown schema may also have appeared after opening the dialog.
        except FileNotFoundError:
            pass
        atomic(path, encode({'schema': 1, **asdict(self)}))
