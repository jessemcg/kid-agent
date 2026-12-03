"""Plain-text fields shared by the Play card and the builder boundary."""
from collections.abc import Mapping

CARD_LIMITS = {'title': 70, 'goal': 240, 'controls': 240}
PLAN_SUMMARY_LIMITS = CARD_LIMITS | {'check': 300, 'changes': 300}
BUILD_BRIEF_LIMIT = 16_000


def plain(text, limit, label):
    if not isinstance(text, str) or not text.strip() or len(text) > limit or any(ord(c) < 32 for c in text):
        raise ValueError(f'Invalid {label}.')
    return text.strip()


def card_changes(fields, original=None):
    if not isinstance(fields, Mapping) or not fields.keys() <= (CARD_LIMITS.keys() if original is not None else set()):
        raise ValueError('Unexpected Play card field.')
    changes = {}
    for field, limit in CARD_LIMITS.items():
        if field in fields:
            value = plain(fields[field], limit, field)
            if len(value.splitlines()) != 1:
                raise ValueError(f'Invalid {field}.')
            if value != original[field]:
                changes[field] = value
    return changes
