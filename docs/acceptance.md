# Kid Agent acceptance

## Offline gamepad

Use the paired disposable Python 3.13 environment, temporary HOME/XDG data and the existing desktop bus. Keep the player in front. Run `python -m unittest tests.test_gamepad tests.test_player`, `python -m tests.player_probe` and `python -m tests.gamepad_probe`. The controller probe substitutes a pipe-backed pad in test processes only; it uses the real window, GLib watch, network restriction, WebKit document script and evaluator. It runs keyboard and standard fixtures and bundled Snake without a download. To opt in to a public gameplay check, obtain `.website/game.zip` from `js13kGames/blind-fear` at `e402937e6e500a7b27db389cc7ea1362420540b7` separately and pass `--blind-fear /absolute/path/to/game.zip`. The probe checks the ZIP hash and supplies temporary import metadata. Watch for the ship to start, move, fire and stop firing; the process exit alone does not prove gameplay.

### Home results — 2026-12-13

- **Real device:** the player detected the USB F310 in XInput mode using xpad, read neutral state, four signed stick ranges, two 0–255 trigger ranges and the hat. The checker said **Gamepad ready** at 320×405 with Sans 16. Escape dismissed it and focus returned to play. **Pending hands-on:** press each button, move both sticks, squeeze both triggers and check the display. In Blind Fear try Start, diagonals and A/RT separately and together. Switch windows while held, unplug during play, reconnect, release to neutral and play again. No physical press, cable cycle or second model was verified.
- **Simulated:** exact key edges including quick taps and overlapping sources, legacy key codes, no keys in standard mode, proportional axes and triggers, idle activation check, editable focus, checker, focus loss, reload, denied/missing pad, disconnect, neutral rearming, reconnect and teardown passed. Over 30,000 motion reports, at most one motion waited and player descriptor samples settled at 121 after starting at 115. Snake turned up. In the pinned public release we saw the ship start, change position and fire. No live library was used.
- **Regression:** `kid-agent --check`, packaged wheel script inspection, all three skill checks, unit discovery (170 cases, 18 opt-in skips), five desktop builder tests, two Create conversation cases, `tests.gui_acceptance` and `tests.import_acceptance` (7 passed, 3 skipped) passed. Forcing the two opt-in import geometry tests on this tiled desktop failed on both the patched and baseline checkouts; an untiled import layout run remains outstanding. The separate compact checker used a fixed-size test window. `tests.player_probe` showed Canvas, WebGL2, audio and Wasm working, blocked external fetch and navigation, zero HTTP requests and a clean native Escape exit. The live document portal mount ID stayed 710.

## Learn — Make a visual

Use a disposable checkout and its paired `project-env`, with temporary HOME/XDG app data. Use the bundled extension and viewer, without installing anything in a Pi profile. Use `KID_TEST_PI=1` for the real Pi loopback cases. No hosted model, parent settings changes or paid requests are needed.

- `python -m unittest -v tests.test_visual`: use real Pi with a loopback provider to verify the visual prompt uses the original question and answer already in context, and advertises only `render_widget`. Exercise the reference, validation, matching tool results, first-draw retention, budgets and cancellation. Test that ordinary questions still use the evidence-only tool set, saved reasoning effort and original history. Check that a missing or conflicting profile package is ignored and a modified bundle fails verification.
- `python -m tests.visual_acceptance`: use a loopback Tutor and the actual offline renderer. Check one visual turn for a double tap, both a chart from measurements and a reveal from ordinary prose, and no provider calls for interaction or resizing. The Tutor PID must stay the same. Check that Read aloud starts and stops in either view, reads the exact original spoken body, and keeps the same playback or preparation when switching views. Exercise cancel, navigation, changed Tutor, failed or replacement follow-up, reset and close, including after the first frame leaves the worker but before GTK publishes it.
- For native keys and pointer checks, use the private X11/DBus procedure in the guide, with its own temporary `XDG_RUNTIME_DIR`, and set `KID_GTK_KEYS=1`. Confirm visible focus, Escape, wide-diagram pan controls, and usable Answer scrolling at normal, short, narrow and 320 × 405 (Sans 16) sizes. Check both appearances and keep the live document portal mount ID unchanged. Verify the draft, Explore next, Wikipedia note, References and original picture are still available when switching back.
- Run the unit suite, `tests.conversation_acceptance`, `tests.speech_acceptance`, bootstrap shell syntax and `kid-agent --check` from the built wheel. The packaged check must pass without an installed extension.

## First save into Play

Use the disposable checkout, paired `project-env` and temporary HOME/XDG
procedure below. Run `--check`, `tests.test_history`, `tests.test_import` and the
loopback Create/import/shared-library GTK fixtures. Check:

- Opening Create, typing, planning, builder playtesting and submission alone do
  not publish. Stop, disconnect, rejection and a cover-only blank draft must not
  commit. Continue can finish an unfinished project under the same project ID.
- Settled success saves exactly one playable **Version 1 · First playable
  version** before child input: exact files, card, cover and pinned import credits.
  `main` equals `v1`, `git fsck --strict` passes and there is no `playtest: manual`
  row. Edits still require Try and retain the reviewed note and manual metadata.
  Restore and confirmed whole-project Trash still work.
- Inject disk/Git failure before publication; **Retry saving** uses the same
  candidate with no new model, fetch or player. After atomic publication, verify
  the receipt, revision and refs; history pending is not “not saved.” A stale
  base never overwrites a kept version. Shared readers never replay a synced journal.
- On a cold or refreshing shelf, at 320 × 405 and with duplicate titles, the
  exact saved card scrolls into view and its **Play** button has focus. Nothing
  launches. Navigation away, another open game and dialogs should not lose focus
  to a late reveal. **Back to games** returns to the originating card.
- Run `python -m tests.game_quality_probe audio` in the offline player. Check
  separate nonzero music, delivery and splash RMS; no sound on page load;
  zero mixed RMS when muted; unmute; Reset without stacked loops; and visual
  feedback with audio deliberately unavailable. Listen separately for a gentle
  repeating phrase and distinct cues before claiming audible quality. Meter
  readings validate rendered signals, not the listening experience.
- In `tests.settings_acceptance`, check default off, staging, Save, discard
  and reopening. Role tests cover inherited environment stripping, missing
  extension and propagation to new Create only. Denied or unavailable desktop
  evidence uses the fallback without broadening import permissions. Only a
  parent-supervised grant followed by the same portal-backed action in a fresh
  process can verify no second prompt; `doctor` or an AT-SPI click does not.

### Home results — first save, 2026-12-06

- A disposable checkout passed `kid-agent --check`, unit and loopback Pi tests,
  GTK first-save/retry, the Create and shared-library workflows, settings,
  scoped import desktop tests, and the offline player isolation check. At
  320 × 405, a cold shelf with an in-flight scan and duplicate titles focused
  and scrolled to the exact saved ID. The live document portal mount ID stayed
  unchanged. No real library or hosted model was used.
- In the real offline audio fixture, peak RMS was nonzero for music (0.024),
  delivery (0.037) and splash (0.016). The mixed meter read 0.000 when muted;
  unmute and Reset returned to one loop. Splash, delivery and Reset still worked
  in the forced silent fallback. This was a signal check, not a listening check.
- Loopback Pi processes verified opt-in environment propagation and the fixture
  simulated denied desktop testing. No real grant was created or reused; no
  “no second prompt” result is claimed.

## Import a GitHub game

- Run `kid-agent --check` and `python -m unittest -v tests.test_import`. The
  offline GitHub fixture covers link parsing, paging, nested assets, exact
  pinned bytes, optional and mixed source notices, cancellation, limits, and separate
  throttling. Publication uses disposable default and shared libraries. Simulate
  failures before and just after the no-replace rename; retry the same project,
  then modify, commit, restore and run `git fsck --strict` with credits intact.
- Run `python -m tests.import_acceptance` on an untiled desktop for real GTK
  and a loopback Pi builder. Check mixed Send/Import keyboard navigation at
  875 × 690 and **320 × 405**, tab/draft preservation, builder-only dispatch,
  one job per activation pair, Stop during fetch, player testing and after
  submission, changing model/effort before dispatch, decline, fallback and
  automatic save/retry. Use `KID_IMPORT_INTERACTIVE=1` on the
  `test_link_uses_selected_builder_save_retry_and_ordinary_modify` case to open
  the real **saved** game from Play: plant a seed, restart and return. The
  worker-player Stop case uses a real disposable player.
- `KID_TEST_DESKTOP_PI=1 python -m unittest -v tests.test_builder_desktop`
  uses the installed Linux Computer Use extension and a loopback provider. The
  import case must refuse setup/window listings, screenshot capture, a foreign
  PID, and a modified keyboard shortcut. It should observe **Seeds: 0 → 1 → 0**
  through the scoped player's web accessibility tree and bind the report to
  those files. Run on an unlocked desktop with verified window targeting. If
  unavailable, the app records the file-check note rather than broadening the scope.
- Opt in to public network access with `python -m tests.import_1024_probe`
  (no model, no real library). It fetches 1024 Moves at
  `d82863909d8b583dc0d4d35228597a8ec3ff0d20`, stages its verified files and GPL
  license, corrects the legacy charset and shader bindings, and renders a new
  cover. In the real player, start the game and look for the teal board and cube.
  Wait out the introductory tutorial, then make one move and Restart. Confirm
  **0 → 1 → 0**, return with **Back to games**, and confirm the check after
  returning. The test publishes exactly one playable v1 in a temporary library
  before opening that copy from disk, without contacting GitHub again.
  No copy of the example or special import rule ships in Kid Agent.

### Home results — GitHub import, 2026-12-04

- Read-only `--check` passed. The 98-case unit/loopback Pi run passed with
  five opt-in cases skipped. The targeted native desktop test passed separately:
  the fixture builder was refused unrelated calls, could plant a seed and
  restart, and its result came from the scoped tree. The GTK import suite passed
  with larger text at both window sizes. In the real manual Try, the seed counter
  changed from zero to one and back to zero; the unchanged library and exact-file
  save/retry checks passed. No hosted builder was used.
- The pinned GitHub probe ran in a disposable local GNOME session with separate
  runtime and app data. A temporary test wrapper captured WebKit's rendered view;
  the teal board and cube were visible in the preview and saved replay. Game
  controls took the counter **0 → 1 → 0** both times. The new cover and credits
  were in the sole v1, and the reopened files matched the preview. These were
  scripted adaptations and observed interactions, not model claims; no claim is
  made about all levels or sounds.
- The player isolation probe reported Canvas 2D, WebGL2, Web Audio, and local
  Wasm; the external HTTP listener received no requests. The existing interactive
  GUI regression and shared-library tests completed with fixture data. The broad
  conversation suite had two failures also reproduced on unchanged `HEAD`: the
  Create choices test timed out waiting for a mapped direct-action button, and
  the narrow Learn reader measured 65 px instead of 100 px. The live document
  portal mount stayed unchanged.

## Time machine and local Git

With the disposable checkout and temporary app data described below:

- Run `kid-agent --check` and `python -m unittest -v tests.test_history`.
  Inspect the fixture's ordinary Git log and immutable tags; `git fsck --strict`
  must pass. Version 3's restored tree must equal version 1 (including binary art
  and `card.json`), with version 2 as parent. Bringing back version 2 again must
  retain all earlier tags. The suite also exercises interrupted publication and
  ref advancement, unchanged previews, stale receipts, uncommitted Files edits,
  missing Git, linked or damaged history, the manifest limit, and branched legacy import.
- Run `python -m tests.gui_acceptance` for real isolated Try and Play on a local
  loopback model and synthetic games. Confirm that v1 exists before **Play**, that
  **Try it** alone never publishes an edit, and that **Commit changes** keeps the exact
  edited note. Check the safe default **Keep preview**, then discard a direct
  edit and verify its instruction returns. Test Files and whole-project Trash.
- Run the conversation acceptance cases `test_time_machine_guided_review_copy_retry_cancel_and_restore`
  and `test_direct_try_failure_and_stale_save_require_fresh_build`. They test a
  real loopback planner and worker, guided discard, note validation, Try status,
  a failed save and retry, no new model calls, stale preview, restart, restore
  cancellation and draft preservation. Try a current or identical version and
  verify **Nothing changed** leaves the version count alone.
- Run `test_time_machine_geometry_keyboard_and_theme` with
  `KID_GTK_GEOMETRY=1` on an untiled display. At **320 × 405** with Sans 16,
  test selection without publication, Tab/arrow focus, wrapping history rows and
  the disabled Commit and Bring back buttons. Check light and dark, and repeat
  with `ADW_DEBUG_HIGH_CONTRAST=1` for a fixture-only high-contrast run. Do not
  change the desktop's saved accessibility preferences.

### Home results — Time machine, 2026-12-04

- Read-only `--check` passed. The 84-case unit suite (including real Git 2.53
  and loopback Pi) passed with four opt-in cases skipped. Journal tests used
  disposable libraries and injected failures; no actual system power cut was
  attempted. Standard Git verified the tags, parent and restored tree, binary
  cover bytes, fixed author, literal note and strict object checks.
- The GNOME GUI fixture passed with actual isolated previews, saved shelf Play,
  Files dispatch, and a fixture Trash destination. A separate native Trash check
  moved a synthetic Snake project with its revisions, Git history and credit.
  The frog counter advanced in both the preview and saved game. The Snake preview showed a blue apple;
  the W key binding was verified in the saved source. The player capability
  probe confirmed Canvas 2D, WebGL2, Web Audio and local Wasm, and the HTTP
  listener recorded no requests.
- At **320 × 405** with Sans 16, GTK geometry and focus checks passed with
  light, dark and high contrast. Fixture captures showed the wrapped review
  controls, version notes, scroll bar, and **Using now**. The isolated Wayland
  conversation run passed the affected cases; the full run had one Create
  choices timeout that also occurred on unchanged `HEAD`. The live document
  portal mount was unchanged. No real projects, settings or model accounts were used.

## Small first builds, detailed handoff, and saved-game ideas

Use the disposable-checkout procedure below. Run `kid-agent --check` before
opening an app window; it verifies the pinned Three.js modules, license and
provenance without initializing a game library. See `tests.test_create` for the
brief and submit UTF-16 limits, details-only receipt changes, manifest capacity,
malformed or stale ideas, and corrupt, conflicting or oversized bundles.

- The loopback Pi GTK fixtures should show just the structured summary. Open
  **Builder details**, compare all its text to the one approved worker message,
  close it without approval, and check focus returns to the button. Try a
  details-only revision with the planner still connected and after reconnect.
  Cancel before build dispatch; send an invalid brief and verify there is no
  approval action. Direct edits still send only the typed instruction.
- Open a saved game through **Play → Modify** and check three ideas before any
  request is made. Try activating a pill twice with a typed draft in the field,
  then try **Pick one** on the clarification. Test Stop and reloading a stale
  revision, and confirm there is no builder request without approval. No
  planner selected should show settings guidance, not start a worker. Exercise
  first-save/reopen, failed or discarded edit previews, legacy games, and restored revisions.
  At 320 × 405 with larger text, check that the first idea receives focus and
  Tab reaches the other two on wrapped rows.
- Run `tests.game_quality_probe` for each fixture below in the isolated player.
  Use the game's own visible controls rather than altering its state. The spatial
  probe opens the exact auto-saved bytes, then simulates no WebGL2 on a temporary copy. Run `tests.player_probe`
  separately for the network backstop; the listener must see no requests.

### First-preview scorecard (scripted fixtures, not model quality)

| Fixture | Discover controls, choose, see a reaction | Style and second beat/replay |
| --- | --- | --- |
| Puddle Post (silly action) | The visible pad controls let the player choose; one pad splashes, the other collects mail. | Lime pads on a dark teal pond; three letters trigger the mailbox's bubble sneeze and drifting pads, then the empty-pad route and Reset. |
| Pocket Constellation (calm puzzle) | Tile buttons flip themselves and their neighbors, with named lit/dark states and a live light count. | A dark-blue 3×3 board with warm star tiles, no timer; a one-move solve offers a different board and Reset. |
| Bathtub Air Mail (spatial) | Direction, distance and Launch controls show a miss, then a hit only when both positions match. | A shaded procedural scene with a gold ring (460 rendered triangles on Home); the first hit changes the target from far right to near left. Reset and both hits worked in the reopened WebGL2 game and the forced Canvas fallback. |
| Snake cosmetic edit | The blue apple appeared in the original board. | Only the apple's color changed in source; title, goal, controls, art and prior revision stayed intact. |

The scorecard checks the workflow and observable behavior of scripted fixtures.
For a separately authorized model trial, record the model, child-sized prompt,
first-preview result for each of the five criteria above (controls, meaningful
choice, reaction, style, second beat or replay), and any extra prompt or edit
needed. Keep those creative results separate. No hosted Create trial was run
for this change.

### Home results — detailed Create, 2026-12-02

- With Pi 1.7.0 and a loopback provider, the actual GTK planner accepted one
  offer with a handoff above 12,000 UTF-16 units. The default Answer contained
  no planner prose; the exact handoff was available on demand and reached one
  fresh worker without the planner transcript. The fixture exercised revisions
  and reconnect, cancellation, direct edit, manual Try and Save.
- Both saved-game entry points presented immediate ideas. One activation pair
  sent one planner user turn with the displayed label and left the draft in
  place. The fixture checked missing planner, stale and stopped ideas, and
  detached buttons. Builder labels appeared only after Save, and ideas from
  a discarded preview were not published.
- `--check`, unit/loopback Pi, conversation, GTK GUI, settings and the three
  scripted player fixtures ran with temporary local home/XDG data. Create
  geometry passed at 875 × 690 and 320 × 405 with larger text. The optional
  narrow Learn geometry case still measured a 65 px reader instead of 100 px,
  matching the unchanged baseline below. The player probe verified Canvas 2D,
  WebGL2, Web Audio and Wasm on Home and recorded no HTTP requests. The live
  document portal mount remained unchanged.

## Regression procedure: revise a saved-game preview

In the paired disposable environment below, run `tests.conversation_acceptance.ConversationAcceptance`
with `test_builder_only_feedback_rounds`, `test_feedback_stop_invalid_unchanged_render_and_stale`,
`test_time_machine_guided_review_copy_retry_cancel_and_restore` and (untiled,
`KID_GTK_GEOMETRY=1`) `test_time_machine_geometry_keyboard_and_theme`. Check
Commit → Ask for changes → Discard keyboard order, dialog focus, wrapping and
scrolling at 320×405 and 875×690 with Sans 16. Cancel/Escape must return focus
without dispatch. Send twice in one dialog must start only one worker, no plan.
Stop, bad output and identical previews retain the tried attempt and draft;
a stale disk base offers Reload instead.

Run `python -m tests.gui_acceptance` with the real isolated player. After the W
edit, try Garden and then Snake after the second feedback round restores the
name. Verify W and the blue apple survive, each replacement needs a new Try,
and only the final edit enters history. Also check ordinary Modify after import,
protected credits, and automatic first saves. Scripted loopback replies test the
workflow, not model quality.

## Regression procedure: planner choices and direct saved-game edits

Use a disposable checkout and its paired `project-env` environment. Keep
HOME and XDG app data temporary; run GTK checks on the existing local desktop
bus. Record `findmnt -M "$XDG_RUNTIME_DIR/doc" -o ID,TARGET,FSTYPE` before
and after. Do not run a second portal session against the live runtime directory.

- Run `kid-agent --check` with fresh HOME/XDG paths and check it creates no
  settings or projects. `tests.test_library` covers one-time concurrent load,
  recovery on either side of sample publication, bad bundles, legacy projects,
  stale revisions, linked paths, lock conflicts, Trash failure, and no reseed.
- Run `python -m tests.gui_acceptance` with fixture models. In the planned
  frog game opened from the saved shelf, press Space or use **Jump** and check that
  the score changes. In Snake, look for a blue apple, then try W in the controls
  preview. Return with **Esc** or **Back to games**. Check the exact worker
  instruction, no planner request for either direct edit, locked Commit until Try,
  no Play card changes for blue apples, and only Controls changed for W.
  The fixture exercises **Files** and **Delete…** on synthetic games. For native
  Trash, set `KID_GUI_REAL_TRASH=1` and use a private `TMPDIR` on the same
  filesystem as HOME. It verifies the retained Snake revisions, covers, credit
  and Git history, including the new restore version.
- Run the unit, loopback Pi, conversation, settings and player suites in the
  [development guide](guide.md#development-and-licenses). Check actual pill activation, write-ins and draft preservation as well
  as rejected choices and Stop during a build. Measure Create and Learn at wide
  and compact sizes, including 320 × 405 with larger text. Check the wrapping
  actions, visible keyboard focus, and that Stop is reachable.

### Home results — planner choices and direct edits, 2026-12-02

- Real Pi 1.7.0 with a loopback provider: the actual Create pill sent one
  planner turn and preserved a write-in draft. Invalid or missing choices left
  the readable answer with a write-in instruction. A reviewed plan did not start
  the worker until approval. The direct path used the selected builder at Medium,
  with no planner selected or contacted and no extra worker after a double click.
- The isolated player showed a blue apple; both direct previews returned through
  **Back to games** and saved only after Try. The saved changes retained Snake's
  ID and original files and credit. The cosmetic edit kept all card lines; the
  controls edit saved exactly the displayed Controls line. Injected W did not
  visibly turn Snake on the live Wayland desktop; the fixture checked the saved
  key binding in source. The planned and shelf frog games both counted Jump.
- Create geometry passed at 875 × 690 and 320 × 405 with larger text on a
  local untiled virtual display with a separate runtime and bus. The regular
  Learn regression checks passed. At 320 × 405, the optional Learn geometry
  check found a 65 px reader versus its expected 100 px, also reproduced on the
  unchanged baseline. Native Trash and the player capability probe passed on
  the live desktop bus. The live document mount ID stayed unchanged. No hosted
  model, real game or paid tokens were used.

### Previous Home results — Create first, 2026-12-02

- Disposable checkout and paired managed Python environment: read-only `--check`,
  49 passing unit/loopback tests (two opt-in external checks skipped), 15 passing
  conversation cases (the optional fixed-geometry case was not counted), and
  settings acceptance passed. A legacy Pong project made with the previous
  bundle loaded with its original manifest and files unchanged.
- The GUI fixture preserved drafts and the planner session across revisits,
  made exactly one new project, and saved a second Snake revision under the same
  ID. Both isolated previews and the saved shelf game registered **Jump**
  (0 → 1) and returned through **Back to games**. Files dispatched one directory
  URI. Cancel and Trash failure preserved the draft, then native Trash moved
  the whole Snake project. Removing the last game focused **Create a game**.
  Deleting an unfinished project from My games preserved the unrelated editor draft.
- Desktop inspection covered wide and 320 × 405 layouts with larger text,
  light/dark/high contrast, forced hover on Files and Modify, and GTK keyboard
  focus state. The compact Pi screen kept the read-only terminal and Stop above
  the navigation. Injected Space/Escape did not reliably reach the Wayland
  player; the preview and player capability tests used the accessible buttons.
  The player probe confirmed local Canvas, WebGL2, Web Audio and Wasm and
  no requests to the loopback listener. The live document portal mount ID
  did not change. No real games, settings or hosted services were used.

The records below describe earlier app versions, including retired Play hints,
Pong as a bundled sample, and starter copies. They are not current workflows.

## First-release acceptance

Executed locally on **Home**, Ubuntu 26.04 / GNOME Wayland, managed Python
3.13.12, WebKitGTK 2.52, and Pi 1.7.0. Fedora, Ubuntu 24.04, ARM64 and other
hosts are targets, not acceptance results. No child data, remote computer,
real child-facing account, or paid model call was used.

| Check | Local result |
| --- | --- |
| Shell and offline Play | Narrow bottom and wide labeled header switchers observed. Checked dark, light with larger text, and high-contrast light with larger text. Space on a focused Learn example populated the question; Enter with online features off preserved it and explained settings. Snake turned with an arrow key; Pong's left paddle moved with W. Back/Escape returned to the originating card, and a forcibly stopped helper left the parent responsive and restored focus. |
| Learn and settings | GTK + real Pi VTE with a scripted loopback chat provider: question, source attribution, approved NASA photograph, follow-up, reset and image-failure text. A Pi session tab switch kept the draft and PID with read-only input and no provider request. The model appeared in the native settings picker. All six picture reference bytes/digests and decoded sizes checked locally. |
| Pi session controls | Real interactive Pi PTY checks verified literal command-like text, the exact active tools, and Stop settling while a tool was still blocked. |
| Create | Real Pi planner and fresh workers against a loopback fixture; choices and exact approved plan, double activation refused, no pre-approval writes, blank and Snake remix previews. Both responded to Space with counter 0 → 1 and were kept in My games. Starter source unchanged. Unit cases additionally exercised failed Keep, retained-version restore, base edits and invalid files. |
| Player | Local CSS, JavaScript module import, Canvas 2D and WebGL2 contexts, Web Audio running after key interaction, successful local Wasm instantiation. Loopback HTTP fetch and external navigation blocked; listener received no requests. Socket restrictions including descendant inheritance and inherited-descriptor cleanup also tested. |
| Maintenance | Disposable HOME/XDG with synthetic Git history exercised install, no-op, source-only update, changed-lock runtime, active-use refusal, interrupted staging, dirty source and non-fast-forward refusal, offline failure, rollback, and uninstall. Game/art/settings sentinel bytes were unchanged. A second disposable history used the full app and real locked uv runtime: `--check` worked without Pi, a source-only release reused the runtime, a changed lock provisioned a second runtime, and the installed rollback/uninstall commands worked. The public URL cannot install until `main` is published. |
| Desktop integration | Staged `.desktop`, launcher and three icon formats validated. The maintained `project-env` environment was explicitly provisioned and the installed development launcher passed `--check`. The GNOME document portal mount ID stayed unchanged during desktop checks. |

The new brown-haired Pixel Pal icon was checked at 32 and 64 pixels on light
and dark backgrounds beside GNOME Calculator, Loupe and Boxes. The symbolic
cowlick and glasses were checked at 16 pixels in both appearances. The 512px
PNG has an alpha channel and four fully transparent corners.

## Latest-answer conversation checks — 2026-12-01

Ran on **Home** only, with temporary app data. The 18-test unit/PTY/search
suite and the three `tests.conversation_acceptance` cases passed. The GTK
cases used real Pi/VTE and a loopback provider: immediate Pi tab and spinner,
visible streamed reasoning only in VTE, a model without reasoning, same-session
follow-up, tab switching without extra requests, and one final card starting at
the question. The failure paths covered Stop during Pi and during text rendering,
startup failure, rejection, uncertain delivery, rendering failure, reset before a
callback, and a failed follow-up preserving the last complete answer. Sources and
photos from a prior turn did not migrate to its follow-up. No hosted image was
needed by the fixtures.

`tests.gui_acceptance` displayed a credited 192×192 fixture photo, replaced
Learn and Play hint turns, and exercised planner → approval → worker → Try →
Keep for both a blank project and a starter remix. The worker's final text could
arrive after Pi closed; editing and Keep stayed locked until the appropriate
approval steps. Both previews were opened and returned through **Back to games**;
injected Space did not change the counter in this run.

Linux Computer Use verified the fixed composer at **320×405** and **400×540**
with larger light-theme text. Scrollbar adjustment reached the last line and
the photo attribution without moving the composer. At **875×690**, isolated
local GTK render captures (after the live screen locked) verified dark mode
with a short card and no scrollbar, and larger high-contrast text with a long
card, a landscape crop, and visible button focus styling without a wrapper hover
background. The landscape and portrait fixtures used the same rounded outline.
Injected Wayland wheel input did not move the reader in the live check;
physical wheel and trackpad input and Tab traversal were not verified. The live
GNOME document portal mount ID did not change during testing.

One authorized live Learn question and one follow-up were submitted through the
GUI using the configured Fireworks DeepSeek Flash Tutor at High reasoning effort. Each opened the running Pi session and then selected Answer
automatically. The first answer had sources and a credited NASA image; the
follow-up replaced it with its own sources and no picture. No parent settings,
model eligibility, or credentials were changed, and no app transcript was saved.

## Explore by tapping — 2026-12-01

Verified locally on **Home** with temporary app data and a loopback Pi provider.
No hosted service, saved Parent settings, or child data was used for these checks.

- The tap-only fixture covered starter → answer → follow-up → answer → follow-up.
  Each tap sent the exact displayed question once, even on double activation; an
  unrelated draft stayed intact. There was one tool-free starter request with
  reasoning Off and two Tutor turns at Medium with shared answer history. No
  starter prompt appeared in that history and neither answer caused another
  suggestion request. Returning from Play, Create or the Pi tab sent nothing.
- GTK checks covered startup and Reset request counts, repeated Reset while
  loading, typed Ask/Enter, offline guidance, and malformed, missing or timed-out
  starter results falling back without a retry. Cancel kept an active turn, draft
  and process; confirming Reset stopped the turn and requested fresh starters.
  Eligibility changes, a submitted question, Reset and close invalidated starter
  jobs. Late starter, render and picture callbacks did not replace the new screen.
  A failed turn kept the last complete answer and its choices. Unit/PTY tests also
  covered duplicate and sensitive suggestions, Markdown heading boundaries,
  authorization at bridge dispatch, and reaping cancelled or timed-out processes.
- Seven GTK conversation cases passed with `KID_GTK_GEOMETRY=1` on an isolated
  local GNOME Wayland display. Measured **875×690**, **875×540**, **630×690** and
  **320×405**; the latter used larger text with wrapped pills and Ask beside the
  field. The compact reader opened at the answer, and its shortcut returned to
  the pills and focused the first one without submitting or changing the draft.
  GTK focus traversal and activation passed. Captures showed a clear focus ring in
  light, dark and high-contrast modes. These were not physical keyboard tests.
- `tests.settings_acceptance` passed. `tests.gui_acceptance` passed Learn source
  and picture display, two Play hint turns, and Create approval → worker → Try →
  Keep for a blank game and a starter remix. Both previews returned through
  **Back to games**; injected Space did not register in the player on this run.
  Learn Reset stayed out of Play/Create, their Stop buttons remained, and the
  live GNOME document portal mount ID stayed unchanged.

### Learn Reset and picture coverage follow-up

Reset now sits on the same row as Answer and Pi session, not in the app header.
It immediately clears the draft and stops the current turn without a dialog;
repeat clicks on the untouched loading screen still coalesce. Verified in seven
GTK conversation tests, with layout checks at 875×690, 875×540, 630×690 and
320×405 (larger text). The earlier confirmation behavior above is superseded.

All six original reviewed images still fetched and decoded. The missing images
for the new weather questions were unmatched topics, not download failures.
Added approved fog, rain, snow crystal and owl references, and removed broad
match terms such as “red” and “stripes” that could show unrelated planets. All
10 catalog images passed the app’s live HTTPS, MIME, digest and size checks on
Home. A GTK preview using the loopback Tutor and the real fog image displayed
it with the Commons credit in References. A separate fixture confirmed that a
matched image failing to load is reported differently from having no match.
The 27-test unit/PTY/search suite and full Play/Create GUI fixture also passed.

A later no-picture report exposed a broader coverage gap: only 4 of the 36
local starter phrasings directly matched the 10-image catalog. Nine reviewed
entries and updated starter subjects brought direct coverage to 19 of 36,
with a match for the first question in each of the twelve themes. All 19
images downloaded and passed the app’s existing validation on Home. A loopback
Tutor preview displayed the real seedling photo with credit and license URL in
References. No-match answers now omit the picture panel; an actual failed
fetch still shows a message. The 28 automated and seven GTK tests passed.

## Wikipedia evidence and Commons pictures — 2026-12-01

These checks supersede the earlier search and picture workflows above. A
separate checkout, locked Python environment and temporary HOME/XDG data were
used on Home. No hosted Tutor or child data was used.

- Offline `kid-agent --check` and 40 automated tests passed, including the
  loopback Pi bridge with two distinct excerpts in one model round and the
  opt-in public Wikimedia smoke. The latter returned the phase and eclipse
  articles and decoded suitable credited thumbnails for germination stages,
  a waxing crescent, a lunar eclipse, and snare wires. File choices are not
  pinned; the smoke checks meaning, decoding and attribution.
- Twelve GTK conversation cases passed on the existing desktop bus. A held
  picture job left both article references and the answer usable; publication
  appended exactly one picture credit without rebuilding the open popover
  or changing text width, scroll position or focus. Narrow mode held no
  blank area. Reset, follow-ups, revocation and close canceled stale work.
  A valid picture did not remove the unsourced label. The optional fixed-size
  sweep could not be measured reliably under the local compositor's tiling.
- Settings and the full GUI fixture passed. Both Create preview games handled
  Space and returned with Escape. The live document portal mount ID was
  unchanged. The loopback fixtures establish the multi-article workflow, not
  how often a hosted Tutor chooses a second article well.

### Representative article pictures

With the public topic `daytime` and visual focus `sunlight on one half of Earth`,
the earlier exact-match rules returned no image. The updated picker displayed
the article's sunrise photograph in a disposable GTK window and showed the
correct credit and license in References. Fixtures also covered an already-seen
lead, an unrelated embedded image, and one broader Commons fallback. The 44-test
unit/loopback/public-API suite and 12 standard GTK conversation cases passed.

## Learn Read aloud — Phonon 40M (2026-12-04)

Work, Ryzen 9 9950X, managed CPython 3.13, stock `ptts==0.8.1`, CPU only.
A disposable checkout and HOME/XDG directories used synthetic answers and the
packaged, hash-verified 40M Q8 model (not the 31M model). The network-denied
worker produced distinct, non-silent 24 kHz mono PCM16 WAVs:

| Voice | Worker wall time | Peak worker RSS | WAV duration |
| --- | ---: | ---: | ---: |
| Zoey | 1.34 s | 329,252 KiB | 12.00 s |
| Easton | 1.23 s | 329,808 KiB | 11.44 s |

An in-flight real worker was cancelled and reaped in about 55 ms. A disposable
copy without the model returned the missing-bundle message without emitting audio.
Tests also covered incompatible CPU flags, bounded request/output and deadline,
malformed WAVs, rapid taps, failed follow-ups, leaving Learn or Answer, reset,
saved voice changes, and close with a late result. No live Tutor or child data was used.

`python -m tests.speech_acceptance` and `--dark` passed in a private X11/DBus
fixture at 320 × 405 with enlarged text. Muted GTK playback reached end for
both voices, replay reused the same WAV with no worker, and the same button
stopped playback. A late picture did not replace the current player. The
speaker's visible focus and separate AT-SPI name were also observed on the
local desktop in both appearances. `GTK_MEDIA=none` showed the inline failure.
The live document portal mount was unchanged. These checks do not establish
subjective audio quality, other distributions, ARM64 or older-laptop performance.

The built wheel (about 65.4 MB) and a test Git archive
(78,356,480 bytes) contained regular files with all expected asset digests.
`kid-agent --check` verified the bundle without media playback. On a local
synthetic release history, the legacy driver refused the oversized archive
without changing the receipt, selected release, settings or games. The new
bootstrap installed successfully after legacy uninstall. Source-only update,
96 MiB cap refusal, rollback and uninstall all preserved private fixture data.

The unit suite (73 cases, 8 opt-in skips), settings acceptance, 14 Learn
conversation cases, full Learn/Create/Play GUI workflow and offline player probe
passed. The full conversation suite was not wholly green; the saved-game direct
button mapping and first-idea focus failures also reproduced on unchanged HEAD
on the live desktop. The direct-edit Stop case passed when rerun in isolation.

## Learn Read aloud — streaming playback (2026-12-06)

Home desktop, Ryzen 9 7950X, CPU-only Phonon 40M / `ptts==0.8.1`. Tested a
locked disposable checkout with temporary HOME/XDG data and the existing local
GNOME/Wayland desktop bus. No live Tutor request, child data, or audio settings
changes. The live document portal mount was unchanged.

`python -m tests.speech_acceptance --benchmark 5` measures from the actual
Learn button handler until the muted real sink's playback position passes the
first nonzero PCM sample. This is not sound measured at the speaker. With a
warm plugin registry, each cell had five fresh workers:

| Voice | Answer words | Median (s) | P90 (s) |
| --- | ---: | ---: | ---: |
| Zoey | 40 | 0.364 | 0.472 |
| Easton | 40 | 0.357 | 0.368 |
| Zoey | 160 | 0.361 | 0.381 |
| Easton | 160 | 0.358 | 0.362 |

Overall median **0.360 s**, P90 **0.374 s** (targets 0.75/1.00 s). Every
160-word tap started playing before its worker exited. In a separate
`--cold-registry` run with an empty registry path, registry initialization took
1.820 s from the first Learn map; tap to the muted sink took 1.422 s because some
initialization had already run before the tap. The unmodified production
`autoaudiosink` also selected the local PulseAudio-compatible sink and drained
an all-zero fixture. These timings do not establish subjective audio quality
or performance on older processors or other systems.

- `python -m unittest discover -s tests -v`: 140 cases, 12 opt-in skips.
  `kid-agent --check`, installer shell syntax, and the GTK conversation
  read-aloud lifecycle case passed.
- `python -m tests.speech_acceptance`: muted playback, sink drain, worker-free
  replay, late picture, and Stop. The two live worker cancellation checks
  took 49 ms before playback and 23 ms while playing; Stop cleared the audio
  queue and did not leave a replayable partial recording. GNOME AT-SPI also
  exposed **Read aloud → Stop reading → Read aloud** on the disposable window.
- `--stall`: clocked sink received identical ordered PCM through two forced
  stalls, including the short last frame. First refill needs 480 ms; a second
  stall waits for completion. `--buffered`, `--no-media` and `--bad-device`
  checked the muted GTK compatibility path, unavailable GTK media, and a
  real sink connection failure with no second playback attempt.
