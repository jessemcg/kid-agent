"""Opt-in network/manual test: python -m tests.import_1024_probe.

Only this test knows the example or its adaptation. No provider or real library.
Use the on-screen controls to verify the *visible* board, one move and restart.
"""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from uuid import uuid4

from kid_agent.games.catalog import GameCatalog
from kid_agent.games.cover import PATH as COVER
from kid_agent.games.files import IMPORT_CREDITS, snapshot
from kid_agent.games.github import GitHubSource, parse_link
from kid_agent.games.import_game import ImportBuild, MANUAL
from kid_agent.player.launch import BuildPlaytest, Player

LINK = 'https://github.com/js13kGames/1024-moves'
PIN = 'd82863909d8b583dc0d4d35228597a8ec3ff0d20'
CONTROLS = '''
<style>
#probe-controls { position: fixed; inset: auto auto 15px 15px; display: flex;
  gap: 6px; align-items:center; padding: 10px; background: #14233d; color: white;
  font: 18px system-ui; border-radius: 10px; }
#probe-controls button { font: inherit; padding: 5px 10px; }
</style>
<nav id="probe-controls" aria-label="Game controls">
<button id="start">Start</button><button data-key="37">Left</button><button data-key="38">Up</button>
<button data-key="40">Down</button><button data-key="39">Right</button><button id="restart">Restart</button>
<output aria-live="polite" id="count">Moves: 0</output></nav>
<script>
const ui = document.querySelector('#probe-controls');
const moves = document.querySelector('#count');
function updateCount() {
  if (moves.textContent !== 'Moves: ' + nbMoves) moves.textContent = 'Moves: ' + nbMoves;
  requestAnimationFrame(updateCount);
}
function startHere() { if (waitingKeyStart) document.onkeydown({keyCode: 13}); }
ui.querySelector('#start').onclick = startHere;
ui.querySelector('#restart').onclick = () => { startHere(); document.onkeyup({keyCode: 82}); };
for (const button of ui.querySelectorAll('[data-key]')) button.onclick = () => {
  startHere();
  const keyCode = Number(button.dataset.key);
  document.onkeydown({keyCode});
  requestAnimationFrame(() => document.onkeyup({keyCode}));
};
updateCount();
</script>
'''
COVER_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 240">
<rect width="320" height="240" fill="#14233d"/>
<path d="M30 158L159 78 290 154 160 222Z" fill="#345f81"/>
<path d="M30 158L160 222 290 154M76 130L204 201M120 103L247 177M75 180L205 104M119 201L246 129" stroke="#74c8cc" fill="none" stroke-width="4"/>
<path d="M112 100L159 69 210 96 159 126Z" fill="#ffde84"/><path d="M112 100L159 126 159 179 112 150Z" fill="#e69155"/>
<path d="M159 126L210 96 210 149 159 179Z" fill="#ba5c4f"/>
<circle cx="251" cy="59" r="17" fill="#7ce5d4"/>
</svg>'''


def try_player(files, title):
    queue = Queue()
    player = Player(files, title, queue.put)
    try:
        print(f'{title}: PID {player.process.pid}. Start, check that you can see the board, '
              'wait for the stage-one tutorial, make one move (0 → 1), try Restart (0), then Back to games.', flush=True)
        if queue.get(timeout=180) != 0:
            raise ValueError('The isolated player did not finish successfully.')
        if input('Was the board visible, and did both the move and Restart work? [yes/N] ').strip().lower() != 'yes':
            raise ValueError('Gameplay was not confirmed.')
    finally:
        if player.process.poll() is None:
            player.stop()


def run():
    job = ImportBuild(parse_link(LINK), BuildPlaytest('1024 Moves probe'),
                      make_source=lambda link: GitHubSource(link, pinned=PIN))
    try:
        inv = job.call('list_source_files', {})
        assert inv['commit'] == PIN and inv['license'] in ('GPL-3.0', 'GPL-3.0-only')
        job.call('stage_source_files', {'files': [dict(source=n, path=n) for n in ('index.html', 'lost.js', 'crate.png')]})
        for before, after in [('avp', 'aVertexPosition'), ('it', 'iTime'), ('res', 'resolution'),
                              ('cp', 'cameraPosition'), ('ac', 'ambientColor')]:
            job.call('replace_text', dict(path='lost.js', old_text=f'(s, "{before}")', new_text=f'(s, "{after}")'))
        credit = f"Adapted for Kid Agent on {inv['adaptation_date']}"
        job.call('replace_text', dict(path='lost.js', old_text='glMatrixArrayType=',
                                      new_text=f'/* {credit}. Match shader inputs to the checked-in shaders. */\nglMatrixArrayType='))
        job.call('replace_text', dict(path='index.html', old_text='<meta http-equiv="content-type" content="text/html; charset=UTF-8">',
                                      new_text=f'<meta charset="utf-8">\n<!-- {credit}. Modern encoding and accessible controls. -->'))
        job.call('replace_text', dict(path='index.html', old_text='</body>', new_text=CONTROLS + '</body>'))
        job.call('set_cover', dict(svg=COVER_SVG))
        job.call('submit_preview', dict(title='1024 Moves', goal='Guide the cube to the exit.',
                                       controls='Start, then use the arrows or direction buttons. Restart to retry.',
                                       test_status='manual', test_result=MANUAL))
        assert job.preview.credits.commit == PIN and job.preview.candidate.files[COVER].startswith(b'\x89PNG')
        with TemporaryDirectory(prefix='ka-1024-') as tmp:
            root = Path(tmp) / 'games'
            catalog = GameCatalog(root)
            dest = catalog.import_destination()
            try_player(job.preview.candidate.files, '1024 Moves — manual Try')
            assert not root.exists()
            job.close()  # No broker or GitHub connection for publication or replay.
            game = catalog.save_import(uuid4().hex, dest, job.preview, model='fixture/1024-probe', thinking='off')
            assert len(catalog.versions(game.id, game.revision).entries) == 1
            reopened, _ = GameCatalog(root).read(game.id)
            files = snapshot(reopened.files)
            assert files == job.preview.candidate.files and PIN.encode() in files[IMPORT_CREDITS]
            try_player(files, '1024 Moves — saved offline replay')
        print('Pinned source, new cover, manual test, v1 Save, and offline replay passed.', flush=True)
    finally:
        job.close()


if __name__ == '__main__':
    run()
