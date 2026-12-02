"""Reviewed starter cards. Each world's rows follow ANGLES in order."""
from dataclasses import dataclass
from random import Random

ANGLES = ('origin story', 'comparison', 'prediction', 'detective clue')
BANK = {
    'living things': (
        (('acorns', 'Where does an oak tree get its first leaves?'), ('coral islands', 'How can tiny animals start an island?'), ('silk', 'Where does a silkworm get its silk thread?')),
        (('moths and butterflies', 'How could you tell a moth from a butterfly?'), ('moss and grass', 'What can moss do without the roots grass has?'), ('penguins and seals', 'How do penguins and seals stay warm in different ways?')),
        (('sprouting beans', 'Which way would a bean root grow in a sideways pot?'), ('octopus camouflage', 'What might an octopus do on a patch of spotted sand?'), ('dandelion seeds', 'Where might a dandelion seed land on a windy day?')),
        (('owl pellets', 'What could an owl pellet tell us about dinner?'), ('tree rings', 'Which clues in a tree trunk mark a dry year?'), ('beaver tracks', 'What clues show a beaver visited a pond?'))),
    'Earth and sky': (
        (('Moon craters', 'Where did the round dents on the Moon come from?'), ('pumice', 'How did a lump of pumice get all its holes?'), ('river deltas', 'How can a river build new land at its mouth?')),
        (('comets and asteroids', 'What gives a comet a tail that most asteroids lack?'), ('mist and dew', 'How is mist different from dew on a leaf?'), ('tides and waves', 'Which moves a whole shoreline more slowly, a tide or a wave?')),
        (('sundials', 'What would a sundial show on a cloudy afternoon?'), ('sand dunes', 'Where might a sand dune move if the wind keeps blowing?'), ('lunar shadows', 'Would a shadow on the Moon move during a lunar day?')),
        (('fossil ripples', 'What do ripple marks in solid rock tell us?'), ('meteor streaks', 'What leaves a bright streak across the night sky?'), ('glacier scratches', 'What scratched long straight lines into a rocky valley?'))),
    'history and discovery': (
        (('paper', 'What did early papermakers turn into sheets?'), ('ancient coins', 'Why did people start stamping pictures on coins?'), ('ice houses', 'Where did people get ice in summer before freezers?')),
        (('wax tablets', 'What could a wax tablet do that a stone carving could not?'), ('old sailing routes', 'Why did sailing home often take a different route?'), ('aqueducts and wells', 'How did an aqueduct bring water from farther away than a well?')),
        (('archaeological layers', 'Which buried floor might be older in an ancient house?'), ('clay seals', 'What would happen to a clay seal if someone opened the jar?'), ('wagon ruts', 'What might years of wagon wheels do to a stone road?')),
        (('shipwreck cargo', 'What could a shipwreck tell us about an old trading town?'), ('ancient menus', 'How can a burnt seed reveal an ancient meal?'), ('pottery fragments', 'What can a broken pot handle tell an archaeologist?'))),
    'art and performance': (
        (('shadow puppets', 'Where does the giant shape in a shadow puppet show come from?'), ('blue pigments', 'Where did painters find blue before paint came in tubes?'), ('stop motion', 'How does a pile of still photos become a moving clay dragon?')),
        (('mosaics and murals', 'How is making a mosaic different from painting a mural?'), ('flutes and reeds', 'What starts the sound in a flute compared with a clarinet?'), ('woodcuts and drawings', 'How is a woodcut print different from a pencil drawing?')),
        (('flipbooks', 'What happens if you flip a flipbook backward?'), ('violin strings', 'What would a shorter vibrating violin string sound like?'), ('stage lights', 'What color might a red costume look under blue light?')),
        (('silent films', 'How can you spot a joke in a film with no spoken words?'), ('perspective', 'What makes a flat painting look like a long hallway?'), ('foley sounds', 'Which movie sounds might really be footsteps made in a studio?'))),
    'words and stories': (
        (('borrowed words', 'How did the word chocolate travel between languages?'), ('Braille', 'Where did the raised dots of Braille come from?'), ('comic lettering', 'Why did comic artists start putting speech in bubbles?')),
        (('narrators', 'How would a fairy tale change if the giant told it?'), ('riddles and jokes', 'What makes a riddle different from a knock knock joke?'), ('scripts', 'How do letters and picture symbols carry meaning differently?')),
        (('word spacing', 'Could you read a sentence with no spaces between words?'), ('rhyming verse', 'What might happen to a rhyme when a poem changes languages?'), ('wordless books', 'Would a wordless story still work with its pages reversed?')),
        (('lost alphabets', 'How can repeated signs help people read a lost alphabet?'), ('onomatopoeia', 'Which words give away their meaning just by their sound?'), ('stage directions', 'What clues tell an actor when to whisper a line?'))),
    'games and numbers': (
        (('chess pieces', 'Where did the knight in chess get its horse shape?'), ('zero', 'Why did people invent a symbol for an empty place in a number?'), ('tangrams', 'Where did the seven pieces of a tangram puzzle come from?')),
        (('dice totals', 'Which is easier to roll with two dice, seven or twelve?'), ('chessboards', 'Are there more small squares or big squares on a chessboard?'), ('dominoes', 'How is counting domino dots different from counting domino tiles?')),
        (('folded paper', 'How many layers would four folds make in a sheet of paper?'), ('coin flips', 'Does flipping three heads change what the next flip might be?'), ('mirror mazes', 'Would a mirror maze still work if its walls were clear?')),
        (('secret codes', 'Which repeated marks might give away a letter in a puzzle code?'), ('number patterns', 'Could two different rules fit the same first three numbers?'), ('knotted loops', 'How could you tell if a tangled loop contains a real knot?'))),
    'inventions and machines': (
        (('hook and loop fasteners', 'What gave an inventor the idea for a fastener made of hooks?'), ('computer punch cards', 'How did holes in paper give early computers instructions?'), ('bicycle tires', 'Why did inventors put air inside bicycle tires?')),
        (('gears', 'Which turns faster when a big gear drives a small one?'), ('arches and beams', 'How does an arch carry weight differently from a flat beam?'), ('kites and gliders', 'Why does a kite need a string but a glider does not?')),
        (('paper helicopters', 'What might happen if a paper helicopter had shorter blades?'), ('pulleys', 'Would an extra pulley always make a load easier to lift?'), ('pendulums', 'What happens to a clock pendulum if its rod gets longer?')),
        (('zipper teeth', 'What does the shape of a zipper slider tell us about its job?'), ('train wheels', 'Why are train wheels shaped a little like cones?'), ('touchscreens', 'What clue tells a touchscreen where a finger landed?'))),
    'food and everyday materials': (
        (('popcorn', 'Where does the fluffy white part of popcorn come from?'), ('chocolate bars', 'How does a bitter cocoa bean become a chocolate bar?'), ('glass bottles', 'How can grains of sand become a clear bottle?')),
        (('soap bubbles', 'Why is a soap bubble easier to blow than a plain water bubble?'), ('spoons', 'Why does a metal spoon feel cooler than a wooden spoon?'), ('toast', 'How is toast different from bread left out to dry?')),
        (('bread dough', 'What might happen to bread dough in a cold kitchen?'), ('raisins', 'What happens when a dry raisin sits in water?'), ('ice cream', 'Would ice cream feel the same if it froze without stirring?')),
        (('corrugated cardboard', 'What secret shape can you spot inside a cardboard box wall?'), ('coffee rings', 'Why does a dry drop of coffee leave a ring at the edge?'), ('apple slices', 'What clues show where air has touched a freshly sliced apple?'))),
    'places and travel': (
        (('time zones', 'Why did railway towns start agreeing on the time?'), ('mountain railways', 'Why did some mountain railways add teeth to their tracks?'), ('compass roses', 'Where did a compass rose on a map get its name?')),
        (('map projections', 'Why can Greenland look bigger on a map than on a globe?'), ('bridges and ferries', 'When might a ferry be handier than a bridge?'), ('roundhouses', 'What can a railway roundhouse do that a straight shed cannot?')),
        (('date line', 'What day would it be after crossing the date line westward?'), ('map scale', 'Would a street still fit if a map showed every brick?'), ('switchbacks', 'Would a zigzag trail feel steeper than a straight climb?')),
        (('contour lines', 'Which lines tell a map reader that a hill is steep?'), ('lighthouse flashes', 'How can sailors tell two lighthouses apart in the dark?'), ('street names', 'What might a street name reveal about a vanished market?'))),
}


@dataclass(frozen=True)
class Card:
    world: str
    angle: str
    subject: str
    question: str

    def brief(self):
        return f'{self.world}: {self.subject} ({self.angle})'


class CardDeck:
    def __init__(self, rng=None):
        self.rng = rng if rng is not None else Random()
        self.screens = []
        self.subjects = {}
        self.last_subject = {}

    def _deal(self):
        # Three columns of worlds. Offset their angle by one each round so
        # every screen differs on both axes and every world sees every angle.
        worlds = list(BANK)
        self.rng.shuffle(worlds)
        columns = [worlds[i::3] for i in range(3)]
        angles = self.rng.sample(range(len(ANGLES)), len(ANGLES))
        for r in range(len(angles)):
            for column in columns:
                self.rng.shuffle(column)
            for row in zip(*columns, strict=True):
                slots = [(world, angles[(r + c) % len(angles)]) for c, world in enumerate(row)]
                self.rng.shuffle(slots)
                self.screens.append(slots)

    def cards(self):
        if not self.screens:
            self._deal()
        cards = []
        for world, a in self.screens.pop():
            key = (world, a)
            if not self.subjects.get(key):
                pool = BANK[world][a]
                bag = self.rng.sample(pool, len(pool))
                if bag[-1][0] == self.last_subject.get(key):
                    bag[0], bag[-1] = bag[-1], bag[0]
                self.subjects[key] = bag
            subject, question = self.subjects[key].pop()
            self.last_subject[key] = subject
            cards.append(Card(world, ANGLES[a], subject, question))
        return tuple(cards)
