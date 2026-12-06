"""Plain-text fields shared by the Play card and the builder boundary."""
from collections.abc import Mapping
import re
import unicodedata

from ..learn.search import unsuitable

COMMIT_LIMIT = 72
FIRST_COMMIT = 'First playable version'
_RESULT = re.compile(r'^(?:added|adjusted|changed|drew|fixed|gave|improved|made|moved|painted|replaced|'
                     r'removed|slowed|sped|swapped|turned|updated) ', re.I)
_PRIVATE_NOTE = re.compile(r"\d{3,}|\b(?:lives? at|named|school|street|avenue|zip code|e-?mail|private|"
                           r"account|log ?in|secret|token|api key|password|username)\b|\w\.\w|[.:!?].", re.I)
_COMMON_KEYS = {'W', 'A', 'S', 'D', 'Space', 'Enter', 'Escape', 'Up', 'Down', 'Left', 'Right', 'Arrow'}

CARD_LIMITS = {'title': 70, 'goal': 240, 'controls': 240}
PLAN_SUMMARY_LIMITS = CARD_LIMITS | {'check': 300, 'changes': 300}
BUILD_BRIEF_LIMIT = 16_000


def plain(text, limit, label):
    if not isinstance(text, str) or not text.strip() or len(text) > limit or any(ord(c) < 32 for c in text):
        raise ValueError(f'Invalid {label}.')
    return text.strip()


def single_line(text, limit, field):
    value = plain(text, limit, field)
    if text.splitlines() != [text] or any(unicodedata.category(c) in ('Cc', 'Cs') for c in text):
        raise ValueError(f'Invalid {field}. Use a single line of plain text.')
    return value


def commit_message(value):
    if not isinstance(value, str) or not 1 <= len(value) <= COMMIT_LIMIT or not value.strip() or not value.isprintable():
        raise ValueError('Write a commit message of 1–72 printable characters on one line.')
    return value  # Deliberate whitespace and punctuation belong to the child.


def screen_commit_note(raw, *, exclude=()):
    try:
        value = commit_message(raw).strip()
    except ValueError:
        return None
    normalized = unicodedata.normalize('NFKC', value)
    if (not _RESULT.match(normalized) or unsuitable(normalized) or _PRIVATE_NOTE.search(normalized)
            or any(c not in " ,'-’—.!?" and unicodedata.category(c)[0] not in 'LMN' for c in normalized)):
        return None

    # Conservatively drop proper names and all-caps tokens, apart from common controls.
    if any(any(c.isupper() for c in word) and word not in _COMMON_KEYS
           for word in re.findall(r'[^\W_]+', normalized)[1:]):
        return None

    def words(text):
        return re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold())

    tokens = words(value)
    phrases = [tokens] if len(tokens) < 7 else [tokens[i:i+7] for i in range(len(tokens) - 6)]
    for source in exclude:
        if isinstance(source, str):
            original = ' ' + ' '.join(words(source)) + ' '
            if any(' ' + ' '.join(phrase) + ' ' in original for phrase in phrases):
                return None
    return value


def card_changes(fields, original=None):
    if not isinstance(fields, Mapping) or not fields.keys() <= (CARD_LIMITS.keys() if original is not None else set()):
        raise ValueError('Unexpected Play card field.')
    changes = {}
    for field, limit in CARD_LIMITS.items():
        if field in fields:
            value = single_line(fields[field], limit, field)
            if value != original[field]:
                changes[field] = value
    return changes
