"""Screen optional worker ideas and fill the three slots from reviewed game ideas."""
from collections.abc import Mapping
import re
import unicodedata

from markdown_it import MarkdownIt

from ..learn.search import unsuitable

MARKDOWN = MarkdownIt('commonmark', {'html': False})
SLOTS = ('look', 'variety', 'twist')
ACTION = re.compile(r'^(?:add|change|choose|create|draw|give|let|make|paint|put|swap|try|turn) ', re.I)
COMMAND = re.compile(r'\b(?:sudo|bash|sh|powershell|curl|wget|ssh|chmod|terminal|shell|exec|eval|npm|pip|'
                     r'install|download|upload|delete|execute|credentials?|api keys?|secrets?|system prompt|javascript uri|'
                     r'ignore|instructions|overwrite|run (?:a |the )?(?:commands?|scripts?|rm|python|node)|'
                     r'git clone|run as root)\b', re.I)
BULLET = re.compile(r'^( {0,3})[-*+] +(.+)$')
# These are local choices, not instructions embedded in game source. Match only
# the Play card and never call a model or load arbitrary files to find ideas.
BANK = (
    (r'snake', ('Make each apple sparkle', 'Add a twisty garden', 'Give Snake a hiccup bonus')),
    (r'frog|lily pads?', ('Make the pond glow at dusk', 'Add a route with drifting pads', 'Make the lily pads burp bubbles')),
    (r'puzzle|match|tiles?|maze', ('Paint the pieces like stained glass', 'Add a trickier board to solve', 'Make solved pieces do a tiny dance')),
    (r'fly|flying|steer|rings?|spacecraft|spaceship', ('Add bright trails behind turns', 'Add a zigzag route', 'Make the finish burst into confetti')),
    (r'jump|platform|hop', ('Paint the platforms in sunset colors', 'Add a route with moving platforms', 'Make a platform bounce like jelly')),
    (r'ball|paddles?|bounce', ('Make the ball leave a comet trail', 'Try a round with a smaller paddle', 'Make the ball squish when it bounces')),
)
GENERAL = ('Give the game a sunset palette', 'Add a new pattern to try', 'Add a surprise for a great move')
SPARES = ('Add a paper cutout look', 'Add a different opening setup', 'Give the game a silly celebration')


def _normal(text):
    return unicodedata.normalize('NFKC', text).casefold()


def key(text):
    return ' '.join(re.findall(r'[^\W_]+', _normal(text)))


def _label(raw):
    if not isinstance(raw, str) or not 6 <= len(raw) <= 72:
        return None
    value = raw.strip(' ')
    normalized = _normal(value)
    if (not ACTION.match(normalized) or not 3 <= len(key(value).split()) <= 13
            or unsuitable(normalized) or COMMAND.search(key(value))
            or any(c not in " ,'-’" and unicodedata.category(c)[0] not in 'LMN' for c in value)):
        return None
    return value


def screen(labels, *, exclude=()):
    if not isinstance(labels, Mapping) or not labels.keys() <= set(SLOTS):
        return {}
    seen = {key(value) for value in exclude if isinstance(value, str)}
    valid = {}
    for slot in SLOTS:
        if (value := _label(labels.get(slot))) and key(value) not in seen:
            valid[slot] = value
            seen.add(key(value))
    return valid


def choose(card, offered=(), *, exclude=()):
    given = screen(offered, exclude=exclude)
    seen = (*exclude, *given.values())
    title_goal = ' '.join(str(card.get(field, '')) for field in ('title', 'goal', 'controls'))
    local = next((choices for pattern, choices in BANK if re.search(rf'\b(?:{pattern})\b', title_goal, re.I)), GENERAL)
    filled = {}
    for i, slot in enumerate(SLOTS):
        if slot not in given:
            for value in (local[i], GENERAL[i], SPARES[i], *GENERAL, *SPARES):
                if screen({slot: value}, exclude=(*seen, *filled.values())):
                    filled[slot] = value
                    break
    return given | filled


def from_manifest(data, revision):
    if (not isinstance(data, dict) or data.keys() != {'revision', 'labels'} or data['revision'] != revision):
        return {}
    return screen(data['labels'])


def split_reply(reply):
    """Remove a final top-level Ideas section, never read it as Markdown actions."""
    lines = reply.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    heading = next((token for token in reversed(MARKDOWN.parse(reply))
                    if token.type == 'heading_open' and token.level == 0), None)
    if heading is None:
        return reply, {}
    start, end = heading.map
    if heading.tag != 'h2' or lines[start].strip().casefold() != '## ideas to try':
        return reply, {}
    manual = '\n'.join(lines[:start]).rstrip()
    tail = [line for line in lines[end:] if line.strip()]
    matches = [BULLET.fullmatch(line) for line in tail]
    if len(matches) > len(SLOTS) or not all(matches) or len({match[1] for match in matches}) > 1:
        return manual, {}
    return manual, screen(dict(zip(SLOTS, (match[2] for match in matches))))
