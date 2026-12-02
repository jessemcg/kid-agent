"""Pure validation, Markdown splitting, and reviewed local question choices."""
import json
from random import Random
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
    ('animal adaptations (owls, geckos, otters)', ('How do owls fly so quietly?', 'Why do otters hold hands?', 'How do geckos climb walls?')),
    ('light and color (prisms, shadows, bubbles)', ('How does a prism spread out light?', 'Why do shadows change size?', 'Why do bubbles shine with colors?')),
    ('plant growth (sprouts, leaves, climbing vines)', ('How do seeds know when to sprout?', 'What do seedlings use before they have leaves?', 'How do vines climb?')),
    ('coasts (surf, sea salt, tides)', ('What makes ocean waves?', 'Why is the ocean salty?', 'How do tides change a beach?')),
    ('sound and music (drums, echoes, whistles)', ('How does a drum make sound?', 'Why do echoes repeat?', 'What makes a whistle high or low?')),
    ('space (the Moon, Mars, Jupiter)', ('Why does the Moon change shape?', 'Why is Mars red?', 'What makes the bands on Jupiter?')),
    ('rocks and landscapes (canyons, caves, minerals)', ('How can water carve a canyon?', 'How do caves form?', 'What makes rocks sparkle?')),
    ('simple machines (gears, ramps, pulleys)', ('Why do gears have teeth?', 'How can a ramp make work easier?', 'How can a pulley lift things?')),
    ('insects and pollination (bees, butterflies, pollen)', ('Why do bees dance?', 'How do butterflies taste?', 'How does pollen travel?')),
    ('ice (icebergs, snow crystals, icicles)', ('Why does ice float?', 'How do snow crystals get six branches?', 'Where do icicles come from?')),
    ('patterns in nature (spiral shells, flowers, stripes)', ('How do seashells grow in spirals?', 'Why do flowers have patterns?', 'Why do some animals have stripes?')),
    ('food science (popcorn, bread, apples)', ('Why does popcorn pop?', 'What makes bread rise?', 'Why do apple slices turn brown?')),
    ('buildings and bridges (arches, cables, beams)', ('How does an arch hold up a bridge?', 'Why do tall buildings sway in the wind?', 'How do cables hold up a bridge?')),
    ('flight (airplane wings, gliders, kites)', ('How does a kite stay in the air?', 'How can a glider fly without an engine?', 'How do airplane wings help a plane lift off?')),
    ('magnetism (compasses, poles, Earth)', ('How does a compass find north?', 'Why do some magnets push each other away?', 'How can a magnet move something without touching it?')),
    ('dinosaurs and fossils (tracks, bones, amber)', ('How can a dinosaur footprint turn into a fossil?', 'How do scientists tell what a dinosaur ate?', 'How can a bug get trapped in amber?')),
    ('maps and navigation (contour lines, scale, directions)', ('How can a flat map show a tall mountain?', 'What does the scale on a map tell us?', 'Why do some maps put north at the top?')),
    ('art and materials (clay, ink, paint)', ('How does soft clay become hard pottery?', 'Why do some paints dry faster than others?', 'How does ink stay on paper?')),
    ('language and writing (alphabets, idioms, borrowed words)', ('Why do some languages use different alphabets?', 'How do words travel from one language to another?', 'Why do we say it is raining cats and dogs?')),
    ('numbers and puzzles (zero, symmetry, probability)', ('Why do we need the number zero?', 'How can you spot symmetry in a picture?', 'Why can a fair coin land on heads many times in a row?')),
    ('Earth in motion (time zones, day and night, seasons)', ('Why do faraway places have different times?', 'Why do some places have longer days in summer?', 'Why are the seasons opposite across the equator?')),
    ('everyday inventions (zippers, Velcro, pencils)', ('How does a zipper join two sides?', 'How does Velcro stick and come apart again?', 'Why can an eraser remove pencil marks?')),
    ('games and sports (spinning balls, balancing, bouncing)', ('Why does a spinning ball sometimes curve?', 'How does a tightrope walker keep their balance?', 'Why do some balls bounce higher than others?')),
    ('history (ancient trade, old cities, historical clues)', ('How do historians learn from objects people left behind?', 'How did traders carry goods across deserts long ago?', 'Why did some old cities build walls around themselves?')),
    ('computers (pixels, touchscreens, binary)', ('How does a computer store a picture?', 'How does a touchscreen know where you tapped?', 'Why do computers use zeros and ones?')),
    ('math concepts (fractions, negative numbers, infinity)', ('Why can two different fractions mean the same amount?', 'When would we need a number below zero?', 'How can there be no biggest number?')),
    ('engineering concepts (prototypes, strong shapes, impact protection)', ('Why do engineers build a model before the real thing?', 'How can triangles make a frame stronger?', 'Why do bike helmets have a layer of foam?')),
    ('children’s books (picture books, repeated lines, narrators)', ('How can a picture book tell a story without words?', 'Why do some books repeat the same line?', 'What changes when an animal gets to tell the story?')),
)
THEME_WORDS = (
    r'fog|clouds?|weather|thunder|rain|raindrops?|snow', r'owls?|otters?|geckos?|animals?', r'light|colors?|shadows?|prisms?|bubbles?',
    r'plants?|vines?|seeds?|seedlings?|sprouts?|leaves', r'oceans?|tides?|waves?|beaches?|surf|coasts?', r'sounds?|music|echo(?:es)?|drums?|whistles?',
    r'moon|lunar|crescent|space|stars?|planets?|sun|mars|saturn|jupiter', r'rocks?|caves?|canyons?|minerals?', r'ramps?|gears?|pulleys?|machines?',
    r'insects?|bees?|pollen|butterfl(?:y|ies)', r'ice|icebergs?|frost|icicles?|water|snow', r'patterns?|spirals?|stripes?|seashells?|nautilus',
    r'food|popcorn|bread|apples?', r'bridges?|buildings?|arches?|cables?|beams?', r'flight|fly|airplanes?|planes?|wings?|gliders?|kites?',
    r'magnets?|magnetism|compass(?:es)?', r'dinosaurs?|fossils?|footprints?|amber', r'maps?|navigation|contours?|scale|directions?',
    r'art|paints?|clay|ink|pottery', r'languages?|words?|alphabets?|idioms?', r'numbers?|puzzles?|zero|symmetry|coins?|probability',
    r'earth|time zones?|seasons?|equator|summer|winter|day|night', r'zippers?|velcro|pencils?|erasers?|inventions?',
    r'sports?|balls?|balance|bounc(?:e[sd]?|ing)|tightrope',
    r'history|historians?|ancient|traders?|artifacts?', r'computers?|pixels?|touchscreens?|binary',
    r'math|fractions?|negative numbers?|infinity', r'engineering|engineers?|prototypes?|triangles?|helmets?',
    r'books?|stories|story|narrators?',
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


class StarterRotation:
    """A per-window shuffled deck: offer every theme before reshuffling."""

    def __init__(self, rng=None):
        self.rng = rng if rng is not None else Random()
        self.remaining = []
        self.previous = ()
        self.cycle = -1

    def draw(self):
        group = []
        while len(group) < 3:
            slots = 3 - len(group)
            if not self.remaining:
                order = list(range(len(THEMES)))
                self.rng.shuffle(order)
                partial = {i for i, _ in group}
                first = [i for i in order if i not in partial and i not in self.previous][:slots]
                # If this group spans two decks, keep its old-deck themes out
                # of the next group as well. Nothing is discarded from either deck.
                if partial:
                    first += [i for i in order if i not in partial and i not in first][:3]
                self.remaining = first + [i for i in order if i not in first]
                self.cycle += 1
            group.extend((i, self.cycle) for i in self.remaining[:slots])
            del self.remaining[:slots]
        self.previous = tuple(i for i, _ in group)
        return tuple(THEMES[i][0] for i in self.previous), self._questions(group)

    @staticmethod
    def _questions(group):
        return tuple(THEMES[i][1][(cycle + j) % 3] for j in range(3) for i, cycle in group)

    def unrelated(self, question):
        # A locally blocked question doesn't consume a normal starter group.
        order = [i for i, words in enumerate(THEME_WORDS) if not re.search(rf'\b(?:{words})\b', question, re.I)]
        if len(order) >= 3:
            self.rng.shuffle(order)
            return self._questions([(i, max(0, self.cycle)) for i in order])
        # Even a blocked question containing all themes can use neutral backups.
        backups = ('Why do balloons stretch?', 'How does a mirror reflect a face?', 'How does soap make foam?',
                   'What makes a rubber band stretchy?', 'How can a paper towel soak up a spill?', 'Why does glass fog up?')
        terms = set(key(question).split())
        unrelated = tuple(q for q in backups if not set(key(q).split()[3:]) & terms)
        return unrelated if len(unrelated) >= 3 else backups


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
