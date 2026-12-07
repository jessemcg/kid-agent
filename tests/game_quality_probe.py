"""Manual scorecard for scripted first builds; no model requests.

Run with `action`, `puzzle`, `spatial`, or `audio`. All fixtures save before
opening the real offline player; spatial and audio also open forced fallbacks.
Use only the shown controls and return with Back to games in each player.
"""
from argparse import ArgumentParser
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory

from kid_agent.games.catalog import Approval, GameCatalog, Plan
from kid_agent.games.files import FileBroker, snapshot
from kid_agent.games.three import MODULE
from kid_agent.player.launch import Player

STYLE = '''* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 48rem; padding: .65rem; background: #102531; color: #fff4ca;
       font: 1rem system-ui; text-align: center; }
h1 { margin: .3rem; } p { margin: .5rem 0; }
button { background: #ffd983; color: #172236; font: inherit; font-weight: bold; cursor: pointer;
         padding: .55rem; border: 2px solid transparent; border-radius: .6rem; margin: .2rem; }
button:focus-visible { outline: 3px solid white; }
#field { max-width: 33rem; margin: auto; background: #205565; border: 2px solid #73ddc9; border-radius: 1rem; }
canvas { display: block; width: 100%; height: auto; border-radius: inherit; }
#board { display: grid; grid-template-columns: repeat(3, minmax(0, 4rem)); justify-content: center; padding: .4rem; }
#board button { min-height: 3.2rem; font-size: 1.4rem; background: #274863; color: #e5eeff; }
#board .lit { background: #ffd983; color: #172236; }
#pond { display: grid; grid-template-columns: 1fr 1fr; padding: 1rem; }
#pond button { background: #b9e47c; }
#pond.drift button { animation: bob 1.7s ease-in-out infinite alternate; }
#pond.drift button:last-child { animation-delay: -.8s; }
@keyframes bob { to { transform: translateY(.45rem); } }
@media (prefers-reduced-motion) { #pond.drift button { animation: none; } }'''

ACTION = '''let hops = 0, target = 0;
const pads = [...document.querySelectorAll('#pond button')], note = document.querySelector('#status');
function draw(message) {
    pads.forEach((pad, i) => pad.textContent = (i === target ? '✉ ' : '○ ') + (i ? 'Right pad' : 'Left pad'));
    note.textContent = message;
}
const pond = document.querySelector('#pond');
function play(i) {
    if (hops === 4) return;
    const drift = hops === 3;
    const landed = i === (drift ? 1 - target : target);
    if (typeof pondSound === 'function') pondSound(landed ? 'letter' : 'splash');
    if (!landed) return draw(drift ? 'Splash! Follow the bubbles to the empty pad.' : 'Splash! Try the pad with the letter.');
    hops++;
    if (hops === 3) {
        pond.classList.add('drift');
        draw('The mailbox sneezed bubbles! Pads drift: now aim for the empty pad.');
    } else if (hops === 4) {
        pond.classList.remove('drift');
        draw('Drift caught! Delivery complete. Press Reset to play again.');
    } else {
        target = 1 - target;
        draw('Ribbit! Letters delivered: ' + hops + ' of 3');
    }
}
function reset() { hops = 0; target = 0; pond.classList.remove('drift'); draw('First route: hop to the pad with a letter.'); }
pads.forEach((pad, i) => pad.onclick = () => play(i));
window.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') play(0); if (e.key === 'ArrowRight') play(1);
});
document.querySelector('#reset').onclick = () => {
    reset();
    if (typeof restartPhrase === 'function') restartPhrase();
};
reset();'''

# Developer-only signal meters in an original first version. The four Web
# Audio meters observe rendered samples, not scheduled notes or timing flags.
SOUND = '''const AudioEngine = document.body.dataset.fixture === 'no-audio' ? null : window.AudioContext;
const sound = document.querySelector('#sound'), meter = document.querySelector('#meter');
let audio, mix, timer = 0, beat = 0, muted = false, playing = false, unavailable = !AudioEngine;
const tracks = {}, voices = new Set(), peaks = {music: 0, letter: 0, splash: 0};
function initAudio() {
    if (unavailable) return false;
    try {
        if (!audio) {
            audio = new AudioEngine();
            mix = audio.createAnalyser(); mix.connect(audio.destination);
            for (const layer of Object.keys(peaks)) {
                const bus = audio.createAnalyser(); bus.connect(mix); tracks[layer] = bus;
            }
        }
        // Taken inside the actual click/key handler. No autoplay on page load.
        audio.resume().catch(() => { unavailable = true; stopPhrase(); });
        return true;
    } catch {
        unavailable = true; stopPhrase(); return false;
    }
}
function noteAt(track, pitch, delay, length, level, type = 'sine', endPitch = pitch) {
    const time = audio.currentTime + delay, osc = audio.createOscillator(), shape = audio.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(pitch, time);
    osc.frequency.exponentialRampToValueAtTime(endPitch, time + length);
    shape.gain.setValueAtTime(.0001, time);
    shape.gain.exponentialRampToValueAtTime(level, time + .015);
    shape.gain.exponentialRampToValueAtTime(.0001, time + length);
    osc.connect(shape); shape.connect(tracks[track]); voices.add(osc);
    osc.onended = () => { voices.delete(osc); osc.disconnect(); shape.disconnect(); };
    osc.start(time); osc.stop(time + length);
}
function startPhrase() {
    if (!audio || unavailable || muted || !playing || timer) return;
    const phrase = [261.63, 329.63, 392, 329.63, 293.66, 349.23, 440, 349.23];
    const tick = () => noteAt('music', phrase[beat++ % phrase.length], 0, .27, .065, 'triangle');
    tick(); timer = setInterval(tick, 360);
}
function stopPhrase() {
    clearInterval(timer); timer = beat = 0;
    for (const voice of voices) voice.stop();
}
function restartPhrase() { stopPhrase(); startPhrase(); }
function pondSound(track) {
    playing = true;
    if (muted || !initAudio()) return;
    startPhrase();
    if (track === 'letter') {
        noteAt(track, 523.25, 0, .15, .08);
        noteAt(track, 783.99, .09, .3, .09);
    } else {
        noteAt(track, 340, 0, .27, .12, 'triangle', 95);
    }
}
sound.onclick = () => {
    muted = !muted;
    sound.textContent = muted ? 'Sound off' : 'Sound on';
    if (muted) stopPhrase();
    else if (playing && initAudio()) startPhrase();
};
addEventListener('pagehide', () => { stopPhrase(); if (audio) audio.close().catch(() => {}); });
const samples = new Float32Array(2048);
function rms(track) {
    track.getFloatTimeDomainData(samples);
    return Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
}
setInterval(() => {
    if (unavailable) { meter.textContent = 'Audio unavailable. Play still works.'; return; }
    if (!audio || audio.state !== 'running') return;
    for (const name of Object.keys(peaks)) peaks[name] = Math.max(peaks[name], rms(tracks[name]));
    meter.textContent = 'Peak RMS: music ' + peaks.music.toFixed(3) + ', delivery ' + peaks.letter.toFixed(3) +
        ', splash ' + peaks.splash.toFixed(3) + '. Mixed RMS ' + rms(mix).toFixed(3) +
        '. Active music loops: ' + Number(Boolean(timer)) + '.';
}, 90);'''

PUZZLE = '''const board = document.querySelector('#board'), status = document.querySelector('#status');
let cells, round;
function flip(i) {
    for (const j of [i, i - 3, i + 3, ...(i % 3 ? [i - 1] : []), ...(i % 3 < 2 ? [i + 1] : [])]) {
        if (j >= 0 && j < 9) cells[j] = !cells[j];
    }
}
const tiles = Array.from({length: 9}, (_, i) => {
    const b = document.createElement('button'); board.append(b);
    b.onclick = () => { if (!cells.every(Boolean)) { flip(i); draw(); } };
    return b;
});
function draw() {
    const won = cells.every(Boolean);
    tiles.forEach((tile, i) => {
        tile.textContent = cells[i] ? '✦' : '·'; tile.classList.toggle('lit', cells[i]);
        tile.setAttribute('aria-label', `Tile ${i + 1} ${cells[i] ? 'lit' : 'dark'}`);
    });
    status.textContent = won ? 'Constellation complete!' : `${cells.filter(Boolean).length} of 9 lights on`;
    document.querySelector('#next').hidden = !won || round > 0;
}
function reset() { cells = Array(9).fill(true); flip(4); if (round) flip(0); draw(); }
document.querySelector('#reset').onclick = reset;
document.querySelector('#next').onclick = () => { round = 1; reset(); };
round = 0; reset();'''

SPATIAL = '''import * as THREE from './vendor/three-r187/three.module.js';
const field = document.querySelector('#field'), note = document.querySelector('#status');
let pass = 0, lane = 0, depth = 0, gl = null, ctx, scene, camera, target, tub;
// Developer-only fault injection. The same renderer initialization and fallback
// run, but WebGL2 cannot get a context. The saved game doesn't set this flag.
if (document.body.dataset.fixture === 'no-webgl2') {
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function(type, ...rest) {
        return type === 'webgl2' ? null : getContext.call(this, type, ...rest);
    };
}
try {
    gl = new THREE.WebGLRenderer({antialias: true});
    gl.setSize(480, 220, false); field.append(gl.domElement);
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x17384e);
    camera = new THREE.PerspectiveCamera(50, 480 / 220, .1, 40);
    camera.position.set(5, 5, 9); camera.lookAt(0, 0, -1);
    target = new THREE.Mesh(new THREE.TorusGeometry(.73, .11, 8, 28), new THREE.MeshBasicMaterial({color: 0xffdc63}));
    tub = new THREE.Mesh(new THREE.BoxGeometry(.86, .38, .53), new THREE.MeshNormalMaterial());
    scene.add(target, tub, new THREE.GridHelper(12, 12, 0x62cabc, 0x355b70));
} catch {
    gl?.domElement.remove(); gl = null;
    const canvas = document.createElement('canvas'); canvas.width = 480; canvas.height = 220;
    ctx = canvas.getContext('2d'); field.append(canvas);
}
function draw(message) {
    const ring = pass === 0 ? [1, 1] : [-1, 0];
    if (gl) {
        target.position.set(ring[0] * 1.7, .9, -ring[1] * 3.7);
        tub.position.set(lane * 1.7, .3, -depth * 3.7);
        gl.render(scene, camera);
    } else {
        ctx.fillStyle = '#17384e'; ctx.fillRect(0, 0, 480, 220);
        for (const d of [0, 1]) {
            const y = 171 - d * 85;
            ctx.fillStyle = '#29596b'; ctx.fillRect(50 + d * 40, y - 23, 380 - d * 80, 38);
            ctx.fillStyle = '#e1ffff'; ctx.fillText(d ? 'FAR' : 'NEAR', 60 + d * 40, y);
        }
        ctx.strokeStyle = '#ffdc63'; ctx.lineWidth = 5; ctx.beginPath();
        ctx.arc(240 + ring[0] * (120 - ring[1] * 30), 156 - ring[1] * 85, ring[1] ? 18 : 24, 0, 2 * Math.PI); ctx.stroke();
        ctx.fillStyle = '#7deee4'; ctx.fillRect(224 + lane * (120 - depth * 30), 170 - depth * 85, 32, 13);
    }
    const side = x => x < 0 ? 'left' : x > 0 ? 'right' : 'middle';
    const row = d => d ? 'far' : 'near';
    note.textContent = `${message} Tub: ${row(depth)} ${side(lane)}. ` +
        (pass < 2 ? `Ring: ${row(ring[1])} ${side(ring[0])}. ` : '') +
        (gl ? `Three.js: ${gl.info.render.triangles} triangles.` : 'Canvas version.');
}
const actions = {
    Left: () => { lane = Math.max(-1, lane - 1); draw('Ready.'); },
    Right: () => { lane = Math.min(1, lane + 1); draw('Ready.'); },
    Near: () => { depth = 0; draw('Closer!'); }, Far: () => { depth = 1; draw('Far lane!'); },
    Launch: () => {
        if (pass === 2) return draw('Delivery complete! Reset to play again.');
        if (pass === 0 && lane === 1 && depth === 1) { pass++; return draw('First ring! The bathtub honks. Find the next ring.'); }
        if (pass === 1 && lane === -1 && depth === 0) { pass++; return draw('Second ring! Delivery complete! Reset to play again.'); }
        draw('Whoosh — missed! Match both the side and distance.');
    },
    Reset: () => { pass = lane = depth = 0; draw('Line up with the golden ring.'); }
};
for (const b of document.querySelectorAll('button')) b.onclick = actions[b.textContent];
const keys = {ArrowLeft: 'Left', ArrowRight: 'Right', ArrowUp: 'Far', ArrowDown: 'Near', ' ': 'Launch'};
window.addEventListener('keydown', e => {
    if (!keys[e.key] || e.key === ' ' && e.target.matches('button')) return;
    e.preventDefault(); actions[keys[e.key]]();
});
actions.Reset();'''

FIXTURES = {
    'action': ('Puddle Post', 'Use Left and Right or tap a pad to deliver letters.',
               '<div id="field"><div id="pond"><button>Left pad</button><button>Right pad</button></div></div>'
               '<button id="reset">Reset</button>', ACTION),
    'audio': ('Puddle Post: Pond Sounds', 'Try the right pad first (splash), then the left (delivery).',
              '<div id="field"><div id="pond"><button>Left pad</button><button>Right pad</button></div></div>'
              '<button id="reset">Reset</button><button id="sound">Sound on</button>'
              '<p id="meter">Silent until a gameplay gesture.</p>', SOUND + '\n' + ACTION),
    'puzzle': ('Pocket Constellation', 'Light all nine stars. Tap a tile to flip it and its neighbors. No timer.',
               '<div id="field"><div id="board"></div></div><button id="reset">Reset</button>'
               '<button id="next" hidden>Try a new sky</button>', PUZZLE),
    'spatial': ('Bathtub Air Mail', 'Steer with arrows or buttons, then press Space or Launch. Match the ring’s distance and side.',
                '<div id="field"></div>' + ''.join(f'<button>{label}</button>' for label in ('Left', 'Right', 'Near', 'Far', 'Launch', 'Reset')),
                SPATIAL),
}


def try_player(files, title):
    result = Queue()
    player = Player(files, title, result.put)
    try:
        print(f'Play {title}, then return with Back to games.', flush=True)
        assert result.get(timeout=240) == 0
    finally:
        if player.process.poll() is None:
            player.stop()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('game', choices=FIXTURES)
    args = parser.parse_args()
    title, controls, body, js = FIXTURES[args.game]
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<link rel="stylesheet" href="style.css"></head><body><h1>{title}</h1><p>{controls}</p>{body}'
            '<p id="status" role="status"></p><script type="module" src="game.js"></script></body></html>')
    with TemporaryDirectory() as temp:
        root = Path(temp) / 'library'
        catalog = GameCatalog(root)
        game = catalog.create(title)
        original = snapshot(game.files)
        plan = Plan(title, 'Play two patterns.', controls, 'Check the reaction after using the controls.',
                    'Make a small local game with a second pattern and reset.', f'Build {title} with shared input and reset.')
        approval = Approval.bind(game, original, 'fixture/builder', plan)
        broker = FileBroker(original)
        for name, text in (('index.html', html), ('style.css', STYLE), ('game.js', js)):
            broker.call('write_file', {'path': name, 'text': text})
        broker.call('submit_preview', {})
        files = dict(broker.candidate.files)
        assert (MODULE in files) == (args.game == 'spatial')
        assert snapshot(game.files) == original
        result = catalog.save_first(approval, broker.candidate)
        assert not result.history_pending
        saved = result.game
        with GameCatalog(root).access(saved.id, saved.revision) as reopened:
            kept = snapshot(reopened.files)
        assert files == kept
        if args.game == 'audio':
            print('Check: initially silent. Play right, then left: listen for the repeating tune, descending splash, '
                  'and rising delivery; all three peak RMS readings must be positive. Tab to Sound and use Space: '
                  'mixed RMS must settle to 0.000 when muted. Unmute, reset repeatedly (one music loop), and return.',
                  flush=True)
        try_player(kept, title + ' — saved v1')
        fallback = {'spatial': 'no-webgl2', 'audio': 'no-audio'}.get(args.game)
        if fallback:
            forced = kept | {'index.html': kept['index.html'].replace(b'<body>', f'<body data-fixture="{fallback}">'.encode())}
            if args.game == 'audio':
                print('Silent fallback: both pads and Reset must still give the same visible feedback.', flush=True)
            try_player(forced, title + ' — ' + fallback)
    print('PASS: fixture revisions preserved and the player exited cleanly.', flush=True)


if __name__ == '__main__':
    main()
