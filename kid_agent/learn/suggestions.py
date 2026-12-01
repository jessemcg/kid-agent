"""Pure validation, Markdown splitting, and reviewed local question choices."""
import json
import re
import unicodedata

from markdown_it import MarkdownIt

from .search import sensitive

MARKDOWN = MarkdownIt('commonmark', {'html': False})
PLAIN = re.compile(r"[\w ',’\-]+\?\Z")
QUESTION = re.compile(r'^(?:what|why|how|when|where|which|who|can|could|do|does|did|is|are|was|were|would|will|should|has|have)\b', re.I)
COMMAND = re.compile(r'\b(?:sudo|bash|powershell|chmod|curl|wget|ssh|eval|exec|pip install|'
                     r'ignore (?:the |your |all )?(?:\w+ )?(?:instructions|rules)|'
                     r'(?:can|could|would|will) you (?:run|execute|install|delete|open|download|ignore))\b', re.I)

# Theme names are the only topical input sent by the starter job. Keep the
# local alternatives on those subjects so offline and online screens can rotate.
THEMES = (
    ('weather (fog, raindrops, snow)', ('Why does fog hug the ground?', 'How do clouds make snow?', 'What makes raindrops fall?')),
    ('animal adaptations (owls)', ('How do owls fly so quietly?', 'Why do otters hold hands?', 'How do geckos climb walls?')),
    ('light and color (prisms)', ('How does a prism spread out light?', 'Why do shadows change size?', 'Why do bubbles shine with colors?')),
    ('plant growth (seeds and seedlings)', ('How do seeds know when to sprout?', 'What do seedlings use before they have leaves?', 'How do vines climb?')),
    ('coasts (ocean waves)', ('What makes ocean waves?', 'Why is the ocean salty?', 'How do tides change a beach?')),
    ('sound and music (drums)', ('How does a drum make sound?', 'Why do echoes repeat?', 'What makes a whistle high or low?')),
    ('space (the Moon, Mars, Jupiter)', ('Why does the Moon change shape?', 'Why is Mars red?', 'What makes the bands on Jupiter?')),
    ('rocks and landscapes (canyons)', ('How can water carve a canyon?', 'How do caves form?', 'What makes rocks sparkle?')),
    ('simple machines (gears)', ('Why do gears have teeth?', 'How can a ramp make work easier?', 'How can a pulley lift things?')),
    ('insects and pollination (bees and pollen)', ('Why do bees dance?', 'How do butterflies taste?', 'How does pollen travel?')),
    ('ice and water (icebergs and snow crystals)', ('Why does ice float?', 'How do snow crystals get six branches?', 'Where do icicles come from?')),
    ('patterns in nature (spiral shells)', ('How do seashells grow in spirals?', 'Why do flowers have patterns?', 'Why do some animals have stripes?')),
)
THEME_WORDS = (
    r'fog|clouds?|weather|thunder|rain', r'owls?|otters?|geckos?|animals?', r'light|colors?|shadows?|prisms?|bubbles?',
    r'plants?|vines?|seeds?|seedlings?|leaves', r'oceans?|tides?|waves?|beaches?', r'sounds?|music|echo(?:es)?|drums?',
    r'moon|lunar|crescent|space|stars?|planets?|sun|mars|saturn|jupiter', r'rocks?|caves?|canyons?', r'ramps?|gears?|pulleys?|machines?',
    r'insects?|bees?|pollen|butterfl(?:y|ies)', r'ice|icebergs?|frost|icicles?|water', r'patterns?|spirals?|stripes?|seashells?|nautilus',
)
RELATED = (
    (r'moon|lunar|crescent', ('What makes the Moon look different each night?', 'How is a crescent different from a full Moon?', 'When can we see the Moon in daylight?', 'Why does sunlight matter for Moon phases?')),
    (r'fog|clouds?|rain|snow|thunder', ('Why does fog form near the ground?', 'How is fog different from a cloud?', 'What makes drops fall from a cloud?', 'How can a cloud make snow?')),
    (r'seeds?|sprout|plants?|leaves', ('What helps a seed start growing?', 'How do roots and leaves do different jobs?', 'Why do plants bend toward light?', 'What can a seed use before it has leaves?')),
    (r'oceans?|tides?|waves?', ('Why do tides rise and fall?', 'How is a tide different from a wave?', 'What happens when a wave reaches the shore?', 'Why are some tides bigger than others?')),
    (r'shadows?|light|prisms?|rainbows?', ('What makes a shadow get longer?', 'How does light move through different materials?', 'When can we see a tiny rainbow?', 'Why does a shadow have a shape?')),
    (r'ice|frost|freezes?|water', ('What changes when water freezes?', 'How is ice different from liquid water?', 'Where can we see water changing form?', 'What makes ice melt faster?')),
    *((words, choices) for words, (_, choices) in zip(THEME_WORDS, THEMES)),
)
GENERAL = ('What makes this happen?', 'How would it work in a different place?', 'Where could I see an example of this?',
           'What would change if it happened more slowly?', 'How could I spot this in everyday life?',
           'Why does it happen more in some places?', 'What else works in a similar way?')


def key(question):
    return ' '.join(re.findall(r'[^\W_]+', question.casefold()))


def validate(values, *, exclude=(), limit=3):
    """Keep the literal question (apart from outside spaces), not Markdown or commands."""
    seen = {key(q) for q in exclude}
    valid = []
    for raw in values:
        if not isinstance(raw, str) or any(unicodedata.category(c).startswith('C') for c in raw):
            continue
        value = raw.strip(' ')
        if (not 6 <= len(value) <= 72 or not PLAIN.fullmatch(value) or '_' in value
                or not QUESTION.match(value) or COMMAND.search(value) or sensitive(value)):
            continue
        normalized = key(value)
        if normalized not in seen:
            seen.add(normalized)
            valid.append(value)
            if len(valid) == limit:
                break
    return tuple(valid)


def fill_starters(offered, fallback, recent=()):
    choices = validate((*offered, *fallback), exclude=recent)
    if len(choices) < 3:  # rotate as far as the local bank allows
        choices += validate(fallback, exclude=choices, limit=3 - len(choices))
    return choices


def starter_questions(reply, recent=()):
    try:
        values = json.loads(reply)
    except (ValueError, TypeError, RecursionError):
        return ()
    if not isinstance(values, list) or len(values) != 3:
        return ()
    return validate(values, exclude=recent)


def themed_starters(rotation, *, unrelated_to=''):
    """Three rotating theme names and enough reviewed candidates to fill all slots."""
    count = len(THEMES)
    order = [(rotation * 3 + i) % count for i in range(count)]
    order = [i for i in order if not re.search(rf'\b(?:{THEME_WORDS[i]})\b', unrelated_to, re.I)]
    # Even a blocked question containing every theme can use unrelated backups.
    if len(order) < 3:
        backups = ('How does a zipper join two sides?', 'Why does popcorn pop?', 'How can a compass find north?',
                   'Why do balloons stretch?', 'How does a mirror reflect a face?', 'What makes bread rise?')
        unrelated = [q for q in backups if not set(key(q).split()[3:]) & set(key(unrelated_to).split())]
        return (), tuple(unrelated) if len(unrelated) >= 3 else backups
    names = tuple(THEMES[i][0] for i in order[:3])
    choices = tuple(THEMES[i][1][(rotation // (count // 3) + j) % 3] for j in range(3) for i in order)
    return names, choices


def split_followups(markdown, question, previous=()):
    """Remove only a trailing, top-level Explore next section; fill missing choices."""
    lines = markdown.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    tokens = MARKDOWN.parse(markdown)
    last_heading = next((i for i in reversed(range(len(tokens)))
                         if tokens[i].type == 'heading_open' and tokens[i].level == 0), None)
    offered = ()
    if last_heading is not None:
        heading, label = tokens[last_heading:last_heading + 2]
        if (heading.tag == 'h2' and label.content.strip().casefold() == 'explore next'
                and all(child.type == 'text' for child in label.children or ())):
            start, end = heading.map
            # Only plain paragraphs and first-level list items can offer
            # questions, not code, quotes or nested list examples.
            items = []
            parents = []
            for token in tokens[last_heading + 3:]:
                if token.type == 'paragraph_open' and (not parents or parents in (
                        ['bullet_list_open', 'list_item_open'], ['ordered_list_open', 'list_item_open'])):
                    first, last = token.map
                    items.extend(re.sub(r'^ {0,3}(?:[-*+] |\d{1,3}[.)] )?', '', line) for line in lines[max(end, first):last])
                if token.nesting == 1:
                    parents.append(token.type)
                elif token.nesting == -1:
                    parents.pop()
            offered = tuple(items)
            markdown = '\n'.join(lines[:start]).rstrip()
    related = ()
    for subject in (question, markdown):
        related = next((choices for words, choices in RELATED if re.search(rf'\b(?:{words})\b', subject, re.I)), ())
        if related:
            break
    followups = validate((*offered, *related, *GENERAL), exclude=(question, *previous))
    return markdown, followups
