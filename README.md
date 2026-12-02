# Kid Agent

Learn something. Play a game. Make one of your own. Kid Agent is a GTK 4 /
libadwaita desktop app. **Play is offline**. Learn, optional hints, and game
planning/building use an explicitly selected Pi model. A submission opens
**Pi session** with a spinner and the real, read-only terminal. It shows Pi’s native startup logo
and lists the extensions loaded for this child session, not the parent’s extensions.
The scrollbar appears only when the session has scrollback. It shows any
reasoning the selected model actually exposes. To share output, select text in
**Pi session**, then press **Ctrl+C** (or **Ctrl+Shift+C**) or choose **Copy** from
the right-click menu. Paste it into another app; typing and pasting into Pi stay disabled.
When the reply is ready, Kid Agent opens **Answer** at the start of the latest formatted turn. Follow-ups
still use the same Pi session. Switching tabs doesn't submit a message or clear a
draft. If a turn fails, the last complete answer stays available; Kid Agent never
retries it automatically.

- **Learn**: Under **Pick a question**, tap a starter to ask it immediately,
  or type your own and press Enter or **Ask**. Tapping a question leaves any draft
  alone. After each answer, **Explore next** offers follow-up questions above the reader. On narrow or short
  windows they scroll with the answer; **↑ Explore next** at the end takes you back
  to the first pill. **Reset**, beside the Answer and Pi session tabs, immediately
  clears the conversation and draft and gets new starter questions. Larger,
  emoji-friendly answers keep citations out of the way. A small **References**
  button after the answer opens the source titles and URLs, plus credits for any displayed picture.
  When enabled, the Tutor consults one Wikipedia article for a straightforward
  question and can use up to three when a comparison or missing detail calls
  for them. Answers without usable evidence say **Not checked against Wikipedia**.
  The answer and references open immediately. If pictures are enabled, a credited
  Commons image may appear afterward. Kid Agent prefers a picture of the exact
  detail but can show a broader illustration of the article instead.
- **Play**: Start with Snake or two-player Pong. **Esc** or **Back to games**
  returns to the same card. **Make it mine** copies a starter into Create.
- **Create**: Start a small project, share an idea, review the plan, and choose
  **Make this game**. **Try it** opens the build's own offline player. When you
  return, **Keep this version** puts the game on the Play shelf. **Versions**
  can restore a previously kept version. **Files** and **Game pictures** let
  you inspect source and local assets. No feature automatically shares a game.

## Maintained checkout (Jesse)

This CPU-only app needs managed Python 3.13, system GTK 4, libadwaita ≥ 1.5,
Noto Color Emoji (for native GTK/Pango font fallback), GTK4 VTE 3.91, WebKitGTK 6.0, Soup 3, Bubblewrap and libseccomp, plus Cairo
and GI development headers for the locked Python packages. PyGObject 3.54
requires **girepository-2.0** (not only the old girepository-1.0). See
[`scripts/install-bootstrap.sh`](scripts/install-bootstrap.sh) for package names.

```sh
P="$HOME/Dropbox/MCGLAW/config_files/scripts/PROJECTS/UvEnvironments/project-env"
"$P" sync KidAgent                        # explicit provisioning, not startup
"$P" check KidAgent
"$P" run KidAgent kid-agent --check
"$P" run KidAgent kid-agent
```

Desktop ID `com.mcglaw.KidAgent`; deploy the corresponding Desktop_Files entry
with `updatedesktopfiles`. If GNOME's launcher PATH does not include Pi,
Kid Agent can also find the managed Pi/Node installation at
`~/.local/share/pi-node/current/bin`. The project does not use sibling
Python/TUI projects at runtime or create an environment in Dropbox. No XREMAP
integration.

## Standalone (after publication)

Targets x86-64 / ARM64 recent Ubuntu (24.04 and newer listed releases) and Fedora
Workstation (42 and newer listed releases). See the separate
[acceptance record](docs/acceptance.md) for what has actually run. Install
[uv](https://docs.astral.sh/uv/getting-started/installation/) as your normal user
first. Keep WebKit's distro sandbox intact. Use either:

```sh
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh -o kid-agent-install.sh
# Review the downloaded script, then:
bash kid-agent-install.sh
```

```sh
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh | bash
```

Run in a terminal. The bootstrap lists missing system packages and asks before
using `sudo` for those packages; it does not remove packages or upgrade the OS.
Afterward, open **Kid Agent** from the launcher or run `~/.local/bin/kid-agent`.
Choose either this installation or the Desktop_Files installation: they use the
same desktop ID and neither is supposed to adopt the other's files.

Close Kid Agent before running `~/.local/bin/kid-agent-update`. Use `--check`
for availability, `--rollback` to switch to the previous retained release, and
`--uninstall` to remove the verified app installation. Source-only releases reuse
the same dependency runtime; changed locks are built and checked in a separate
runtime before activation. The launcher, installed driver, selected and retained
releases are receipt-bound, and the updater refuses local modifications instead
of rewriting them. No automatic updates, no updates to Pi, no editable checkout
or runtime imports of sibling apps. Maintainer releases must preserve the
bootstrap driver's install/receipt contract; changing that contract requires a
new installer. An uncatchable interruption can leave inactive staging content;
the dispatcher still launches the selected release and maintenance refuses to
adopt unknown directories. Do not delete their parent directories as a repair.

## Optional online setup and eligibility

**Online is off by default.** Check that the selected model accounts allow
this specific use, not just that they authenticate. A consent switch does not
grant permission. **Leave a route disabled if the applicable terms do not clearly allow it.**
No credentials ship with the app.

- Install an independently managed [Pi](https://github.com/earendil-works/pi),
  tested with Pi 1.7.0, on Node.js 22+. Configure its model provider authentication
  normally. Kid Agent uses the existing trusted Pi credentials and a private run
  profile instead of loading global extensions/settings. Pi checks for `fd` and `rg`
  even in read-only sessions. Kid Agent reuses these helpers from Pi’s installed
  `bin` cache when available; Pi can also find `fd` (or `fdfind`) and `rg` on the
  launcher’s PATH. If missing, Pi warns rather than downloading at startup. In **Parent settings**,
  choose the Tutor, Game planner and Game builder models you need, and set each
  model's **Reasoning effort** if it supports reasoning. Effort defaults to Off;
  Pi maps the requested effort to what the model supports. Before enabling model
  services, verify the selected accounts in **Online features**, then click
  **Save**. Kid Agent shows whether the save succeeded. Changes affect new
  sessions. A missing or unavailable model is not replaced automatically.
- In **Parent settings → Online features → Wikipedia for Learn**, choose
  **Off**, **Articles only**, or **Articles and pictures**, then **Save**. This
  choice is independent of model eligibility; it never starts a Tutor on its
  own. No API key or extension is needed. Previous search and picture settings
  do not grant Wikimedia permission. Kid Agent does not modify existing Pi
  extensions or their settings.
- Opening Learn the first time or resetting it can automatically send one
  private starter request to the currently eligible Tutor. It includes age guidance
  and three educational themes, never the child's draft or conversation. Learn
  shuffles 29 themes each time it opens and goes through them all before repeating
  a theme. The 87 reviewed offline starter questions use the same rotation.
  The helper requests reasoning Off for that one call without changing the saved
  effort. It does not use evidence tools or show a Pi session. If Tutor access is
  off, Pi is missing, or the request fails or reaches its 10-second deadline, Learn
  offers reviewed local questions. Those questions are available offline, but
  getting an answer requires enabling an eligible Tutor in Parent settings.
- When a child asks a question, the selected Tutor receives it at the saved
  reasoning effort. Wikipedia is the only external source for answer text;
  when no article is delivered, the Tutor can still explain from general knowledge.
  Follow-up pills come with the answer, not a separate request. Model services
  receive prompts, age guidance, and relevant game or evidence content; they may
  retain data and charge you. Wikimedia receives only short screened topics and
  ordinary connection data, not the child's age, full question, draft, answer,
  or history. Play remains offline.
- In picture mode, Kid Agent checks files in the most relevant consulted
  article, including its representative image, then may search Commons once.
  It shows one non-clickable still image. If no suitable, credited image can
  be loaded, the area stays blank. Commons is not curated for
  children, and filtering is not a guarantee. **References** shows the file
  title, attribution, license and Commons file page. Images and duplicate
  checks stay in memory until the app closes, including across Reset. Turning
  pictures off clears the picture and its credit without clearing the answer.

Settings live in `$XDG_CONFIG_HOME/kid-agent`; projects, ordinary source and
retained versions are in `$XDG_DATA_HOME/kid-agent/projects/`. Conversation and
build data are temporary; Learn image bytes are in memory. Keepers and settings
are not removed by maintenance. Installation state uses
`$XDG_STATE_HOME/kid-agent-install` (standard XDG defaults apply). This is a
household application, not a locked-down Linux account.

## Game compatibility

Use local HTML, CSS, JavaScript modules, Canvas 2D and local assets. Web Audio,
WebGL/WebGL2 and local WebAssembly depend on the system/player; test manually.
WebGPU, proprietary codecs, CDN code, multiplayer services, and arbitrary
Chromium games are not supported promises. No game is marked “agent tested.”
Image generation/editing and computer-driven playtests are future milestones;
there are no controls implying those capabilities already work.

## Development and licenses

```sh
"$P" run KidAgent python -m unittest discover -s tests -v
KID_TEST_PI=1 "$P" run KidAgent python -m unittest discover -s tests -v
# Opt-in live public requests about fixed test topics only:
KID_TEST_WIKIMEDIA=1 "$P" run KidAgent python -m unittest -v tests.test_search_live
# On the active local desktop; uses only fixture model and Wikimedia responses:
"$P" run KidAgent python -m tests.settings_acceptance
"$P" run KidAgent python -m tests.conversation_acceptance
# Also measure the Learn breakpoints on a desktop without forced window tiling:
KID_GTK_GEOMETRY=1 "$P" run KidAgent python -m tests.conversation_acceptance
"$P" run KidAgent python -m tests.gui_acceptance
"$P" run KidAgent python -m tests.player_probe
```

The application, icon and documentation use GPL-3.0-only (`LICENSE`). The
starter games are Steven Lambert's **Basic Snake** and **Basic Pong**, licensed
CC0-1.0. Each original notice, revision, digest and adaptation note lives under
[`kid_agent/resources/starters/`](kid_agent/resources/starters/). The original
starter thumbnails and initial blank game template are also dedicated CC0-1.0.
Independent child creations do not receive this application's license. Online
Learn pictures may be copyrighted; see the credit and reuse terms in References.
