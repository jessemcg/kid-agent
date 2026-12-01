from dataclasses import asdict, dataclass
import re
from .paths import atomic, config, encode, manifest, private_dir

MODEL = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\Z')


@dataclass(frozen=True)
class Preferences:
    age: int = 10
    online: bool = False
    tavily: bool = False
    tutor: str = ''
    planner: str = ''
    builder: str = ''
    eligible_models: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.age) is not int or not 8 <= self.age <= 12:
            raise ValueError('Choose an age from 8 to 12.')
        if type(self.online) is not bool or type(self.tavily) is not bool:
            raise ValueError('Invalid online setting.')
        for selection in (self.tutor, self.planner, self.builder, *self.eligible_models):
            if not isinstance(selection, str) or len(selection) > 240 or (selection and not MODEL.fullmatch(selection)):
                raise ValueError('Invalid model ID.')
        if self.online and (not self.eligible_models or not all(m in self.eligible_models for m in (self.tutor, self.planner, self.builder) if m)):
            raise ValueError('Verify eligibility for the selected model accounts before enabling online features.')

    def authorized(self, model):
        return bool(self.online and model and model in self.eligible_models)

    @classmethod
    def load(cls):
        try:
            value = manifest(config() / 'settings.json')
        except FileNotFoundError:
            return cls()
        value.pop('schema')
        models = value.pop('eligible_models', [])
        if not isinstance(models, list) or len(models) > 3:
            raise ValueError('Invalid model eligibility settings.')
        return cls(**value, eligible_models=tuple(models))

    def save(self):
        atomic(private_dir(config()) / 'settings.json', encode({'schema': 1, **asdict(self)}))
