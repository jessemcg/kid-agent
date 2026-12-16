# Kid Agent user and maintainer guide

## Learn, Create, and Play

Learn something. Make a game. Play what you made. Kid Agent is a GTK 4 /
libadwaita desktop app. **Play is offline**. Learn and game planning/building
use explicitly selected Pi models. A submission opens
**Terminal** with a spinner and the real Pi terminal. It shows Pi’s native startup logo
and lists the extensions loaded for this child session, not the parent’s extensions.
The scrollbar appears only when the session has scrollback. It shows any
reasoning the selected model actually exposes. To share output, select text in
**Terminal**, then press **Ctrl+Shift+C** or choose **Copy** from the right-click menu.
In Create, click the terminal and type directly into Pi while planning or building your own game. Enter sends a message;
Pi handles its normal shortcuts, slash commands and `!` shell commands. Shell commands run as your desktop
user, not inside the game sandbox. Use Create's plan and build controls for results you want to review and save.
Learn and GitHub imports have a read-only Pi terminal.
When the reply is ready, Kid Agent opens **Answer** at the start of the latest formatted turn. Follow-ups
still use the same Pi session. Switching tabs doesn't submit a message or clear a
draft. If a turn fails, the last complete answer stays available; Kid Agent never
retries it automatically.

- **Learn**: Type your question and press Enter or **Ask**, or tap a starter under
  **Pick a question**, just below the input. Tapping a suggestion leaves any draft
  alone. **Explore next** offers follow-up questions at the end of the answer,
  below any picture or interactive visual. **Start over**, beside the Answer and Terminal tabs, immediately
  clears the conversation and draft and gets new starter questions. Answers use
  larger text, with an occasional heading emoji and citations tucked away. Tables in Learn and Create answers have selectable cells that wrap to fit the window. Very large tables stay as plain text. Tap **Read aloud** beside
  a completed answer to hear it offline. Reading normally starts while the rest
  of the speech is still being prepared. On a slower computer, it may wait a
  little longer at the start or pause briefly to catch up. Tap the same button
  to cancel preparation or stop reading. Once the full recording is ready you
  can replay it without preparing it again; leaving the Answer tab or starting another question clears it. Nothing
  is read automatically. Change **Read-aloud voice** in **Settings → General**
  and choose **Save** to use **Zoey (female)** (the default) or **Easton (male)**.
  Choose the **Make a visual** chart icon beside **Read aloud** to ask the same Tutor to show its finished answer with pi-openui. The Tutor uses the same conversation without searching again. Keep reading the original while it works, or choose **Cancel**. The visual opens inside **Answer**. Tap its tabs or details to explore; use **Explore next** to ask a new Tutor question. The **Show text** lined-card icon (or **Esc**) restores the original; the **Show visual** chart icon reopens the same visual with its details still open, without another model request. The visual is temporary. **Read aloud** is available in both views and always reads the original answer. If you’re already listening, switching views keeps the audio going.
  A small **References**
  button after the answer opens the source titles and URLs, plus credits for any displayed picture.
  The Tutor consults one Wikipedia article for a straightforward
  question and can use up to three when a comparison or missing detail calls
  for them. If the introduction isn't enough, the Tutor can open the article text
  and jump to the section that answers the question. Answers without usable evidence say **Not checked against Wikipedia**.
  The answer and references open immediately. A credited Commons image may appear afterward. Kid Agent prefers a picture of the exact
  detail but can show a broader illustration of the article instead. Tap the picture
  to see the full image in a larger viewer; press **Esc** or **Close** to return
  to the same spot in the answer. Enlarging it does not download another image.
- **Create**: Type a game idea and choose **Send** or press **Ctrl+Enter**.
  Press **Enter** for a new line in any game description or change. The text wraps
  as you type, and longer drafts scroll inside the box. Nothing is sent or created
  just by opening Create, typing, or switching tabs. Create sends your submitted words to the selected model
  without checking for personal details, so leave private information out. Once Pi accepts a planning or building request,
  Kid Agent waits without a time limit. Choose **Stop** to cancel. A lost connection is not retried automatically.
  If the planner asks a
  question, tap a blue button under **Pick one** or type your own answer. A tap
  doesn't clear your draft. With desktop support, the planner can open a temporary game window, try a move,
  and use what it sees to shape the plan. Experiments do not create or save a game. Choose **Modify plan** to see three suggested changes below the plan. Tap one to request it immediately,
  or write your own in **My change to the plan** and press **Ctrl+Enter** or choose **Send change** for a revised plan, or choose **Make this game**
  to approve building and saving the finished first version. For an existing game, the plan names the game and shows **What will change** first. A saved game offers **Modify this game** instead. **Builder details** opens the full, read-only handoff;
  closing it doesn't approve the plan. Create aims for a small, finished game:
  a satisfying move or choice, a visible reaction, and a twist or reason to
  play again. On a saved game, **Pick an idea to plan** offers three change
  ideas immediately. Tapping one starts planning without replacing your draft
  or starting a build. The ideas need no model request to appear; planning
  still needs a selected Game planner. **Plan it** (or **Ctrl+Enter**) also starts the
  guided conversation for a typed change. If you already know it, choose **Make this
  change** instead. That needs a Game builder but no Game planner. On a saved game, both Pi sessions start inside a private working copy of the selected game. The planner can read its source directly; the builder edits a fresh copy of the approved base. The builder’s file tools, terminal, and playtest see the same files. Neither session edits the saved version in place. **Start over** returns to a fresh game idea without changing a saved game.
  When an approved original build finishes successfully, Kid Agent saves it as
  **Version 1 · First playable version** and makes the first local Git commit.
  It opens **Play** and focuses the new game's **Play** button, without launching
  the game. If you've left Create or have a dialog open, the game saves without
  moving you. Original games include music and effects: play a move to start
  sound, or use the game's **Sound on/off** button to mute both. Stopping a build
  or losing the connection before it finishes does not save a playable version.
  If **Retry saving** appears, it uses the same finished game without contacting
  the model again. If version history is pending, the game is already playable.
  When editing a saved game (including a saved import), choose **Ask for changes**
  before or after **Try it**. Say what went wrong or what to keep, for example:
  “W stops working after I restart. Keep the new colors.” Enter adds a line.
  **Send** or **Ctrl+Enter** asks the Game builder to revise this preview without
  a new plan. **Cancel** or Escape sends nothing. You can ask again as often as
  you like. If a revision fails or you stop it, reopen **Ask for changes** to
  edit your request. Your previous preview is still there.

  **Try it** opens the isolated player. Try each new preview yourself; a builder
  playtest doesn’t count. Review the **Commit message** (1–72 printable characters
  on one line). Your own edits to the note stay with you. **Commit changes** saves
  just the final version. **Discard changes** clears all attempts and returns to
  the original instruction or plan, leaving the saved game alone.
  From **Play → Modify**, open **Time machine** beside **Files** to see every
  saved version. Choose a row, then use **Bring back version …** to confirm.
  This makes a new version with the older contents, without Pi or another Try.
  Your newer versions stay in the list. Identical files and Play card details
  don't make another version.
  The builder illustrates each new game's library cover from its idea during the first build. Ask to change the cover just like any other edit; otherwise it stays the same. If the illustration fails, the game can still be saved with the games icon.
  The new save can carry three screened ideas from the builder; reviewed local
  ideas fill gaps and work for older and restored versions, too.
  If the saved game changed while you were building, reload the files and build
  again. For a fresh idea, use **Start over** to clear the conversation. Choose **Play** in the top menu to find saved games.
  Unfinished projects are also in **Play**, with **Continue** instead of a play button.
  **Files** opens the selected project's current saved folder in the system file
  manager. If you edit a Git-backed game there, keep those edits through Create
  before bringing back a version. Changes to the files or Play card after review
  require reopening the game.
- **Import a GitHub game**: In a fresh **Create** session, paste a public repository
  link like `https://github.com/owner/game` (a trailing slash or `.git` is fine), then choose
  **Import game**. **Send** or **Ctrl+Enter** plans written ideas instead. Use the repository link,
  not a branch, file or page link. The selected **Game builder** prepares and tests the
  default-branch snapshot and draws a new cover; no Game planner or image model is needed.
  When it finishes successfully, Kid Agent saves **Version 1 · First playable version**
  in **Play**, without launching it. Pasting a link or using the keyboard shortcut in the box does not start an import.
  **Stop** before a successful turn or a declined import leaves no new Play card.
  **Retry saving** doesn't contact GitHub or the builder again. Expand **Import details**
  to see the pinned source, license information and test note. The import keeps the
  upstream sound or intentional silence. **Play**, **Modify**, **Files**
  and **Time machine** then work offline for that copy. Importing the same repository again
  makes another independent game, not an update.
- **Play**: Play saved games without a model, or choose **Modify** to open that
  same game in Create. **Esc** or **Back to games** returns to the originating
  card. The library starts with one editable Snake example, credited to Steven
  Lambert. **Delete…** moves the whole project, including previous versions, to
  desktop Trash after confirmation. No permanent-delete fallback; deleting
  Snake does not make it reappear. Play uses the library selected in Settings.

### Play with a gamepad

Plug in one USB gamepad. For a Logitech F310, put the switch on the back on **X** before connecting. Open **Play → Blind Fear** as usual. You don’t have to import it again or save a new version.

| Gamepad | Blind Fear | Also works like |
|---|---|---|
| Start | Start, advance or replay | Enter |
| Left stick or D-pad | Steer, including diagonally | Arrow keys |
| A or right trigger (RT) | Hold for the main action; release to stop | Space |

Try the stick or D-pad in **Snake** too. Keyboard and mouse still work. The defaults won’t drive a mouse-only game or one that uses different keys. Choose **Modify** and describe the buttons you want.

Open the gamepad icon at the top to check buttons, both sticks and trigger pressure. **✓ Gamepad ready** means the player can read it. For **– No gamepad found** or **! Can’t read gamepad**, check USB and the X switch, then reconnect. Input goes only to the checker while it’s open; the game clock can keep running. Choose **Done** or press Escape, then release the controls before playing. Escape during play goes back to your games.

For a new game, ask Create for keyboard and controller controls together. For example, “Let me steer gently with the left stick and aim with the right stick.” Games with their own controls use one `<meta name="kidagent-gamepad" content="standard">` in `index.html` instead of automatic key presses. They can poll `navigator.getGamepads?.()?.[0]` every animation frame. The slot stays empty until you use the pad and clears on disconnect or focus loss. Axes are left X/Y then right X/Y (−1 to 1); buttons are A/B/X/Y, LB/RB, LT/RT, Back/Start, stick clicks, up/down/left/right and center. Button pressure goes from 0 to 1. This supports one similar Linux gamepad, not every older layout, rumble or multiplayer.

### Games you can import

Use a small, self-contained HTML/CSS/JavaScript game at the root or in a checked-in
web folder, or a small checked-in web release ZIP (including `.website/game.zip`) with
`index.html` at its root. Edits to an imported release start from its bundled files.
No servers, native engines, dependency installs, other archives, submodules,
CDNs or Wasm builds. The final game fits the ordinary 1,000-file, 100 MiB per file and
250 MiB total limits, including cover and credits. Kid Agent can copy large scripts
directly and copy a folder of images, sounds and fonts in one step. Web release
ZIPs can be up to 100 MiB compressed. A license file or recognized license is not required. Missing, custom, or mixed
terms do not block import. The repository link, exact commit, available notices,
and adaptation credit travel with Files and Git copies. Importing does not grant
reuse or redistribution rights; check the original terms before sharing a copy.

GitHub receives credential-free requests for the public repository and its files.
The Game builder's provider receives the submitted link, relevant source text and
any accessible gameplay observations; binary assets are copied locally. During an
import the desktop tools can inspect only the verified disposable player's accessible
game content and send limited gameplay input. They cannot take desktop screenshots.
Canvas-only or unverifiable results say, “The files passed their checks. Try the
controls yourself.” A known-broken game is repaired or declined. No saved game
gets an “agent tested” badge.

### Remember desktop permission for Create (optional)

1. In the Linux account the child uses, open **Settings → General**,
   turn on **Remember desktop permission for Create**, choose **Save**, and start
   a fresh Create session. When GNOME first requests access, the **parent**
   selects the intended screen if asked, enables **Allow Remote Interaction**
   if needed, leaves **Remember This Selection** checked, and clicks **Share**.
   Kid Agent never clicks or bypasses this dialog. The switch is off by default
   and is a preference, not a grant.
2. The [installed binary's RemoteDesktop v2 support](https://github.com/agent-sh/computer-use-linux/blob/v0.7.64/README.md)
   uses the portal's [restore-token mechanism](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html).
   Later compatible processes can reuse the grant. Pointer, keyboard and
   keyboard-with-clipboard grants are separate; a different request can prompt
   again. The binary manages its `0600` token files under
   `${XDG_STATE_HOME:-$HOME/.local/state}/computer-use-linux/`. Keep them
   machine-local; do not print, copy or sync them. This is a local account/portal
   grant, not a permission exclusive to one executable. Close sensitive windows
   before Create sessions.
3. A **Screenshot** prompt is separate: the switch does not preapprove
   screenshots or guarantee a prompt-free desktop. Use scoped accessibility
   observation without screenshots when sufficient; test visuals when needed
   and permitted. If persistence is unsupported, denied, revoked, or the display
   selection changed, respect GNOME's prompt and continue without desktop tests
   when possible. No RDP service or blanket permission-store changes are needed.
4. To stop future reuse in Kid Agent, switch it off, **Save**, and end existing
   Create sessions. Use GNOME's stop-sharing control to end active sharing.
   Turning the switch off does not revoke permissions OS-wide.

### Share one games folder with your household

1. Jesse chooses a writable Dropbox folder and marks it available offline.
   It can already contain other files; no ownership or mode change is needed. In **Settings → General → Games folder**,
   choose that folder, **Save**, then confirm **Start library**. The chosen folder
   itself is the library; Kid Agent does not put a `projects/` folder inside it.
2. **After Dropbox finishes syncing**, Kelly marks his local copy available offline,
   then chooses his local path to the same folder and saves. If Kid Agent offers
   to start an empty library on Kelly’s computer, cancel and wait for sync. There is
   no Dropbox account or connection to set up inside Kid Agent.
3. Saved and unfinished games appear in **Play** as their files arrive, without
   restarting either app. Both people can play. **Take turns on the same game**:
   only one person at a time should Modify, save/commit, restore, delete, or edit
   through **Files**. Close your work and let Dropbox finish syncing before the
   other person starts. Dropbox propagates deletions as well as saves. Kid Agent
   does not merge edits or resolve Dropbox conflicts.

Games already in either default library stay there. **Use default → Save**
returns to the original collection; switching never copies, merges, moves or
removes existing games. A complete existing Kid Agent library copied to a
separate dedicated folder can be used in place; Kid Agent adds its identity
without rewriting the games. A new shared library starts empty.

Use compatible Kid Agent versions and share only with trusted household
members. The chosen folder needs read, write and search access; shortcuts
through filesystem symlinks are resolved when selected. Game files must be available offline. Keep the complete tree, including dotfiles, retained revisions, Git
objects/refs and required directories (even empty Git ref directories). A sync
client that omits files or directories may not work. Dropbox does not need to
preserve owner-only permissions. Give each participant **Can edit** access in
Dropbox and make sure their Linux account can read and write the local copy. If the folder
is unavailable, use **Retry** in Play or choose another folder in Settings.
If a game is waiting for files, let sync finish before editing it. Play cannot
detect every missing optional asset or tell you when Dropbox is done.

## Maintained checkout (Jesse)

This CPU-only app needs managed Python 3.13, system GTK 4, libadwaita ≥ 1.5,
Noto Color Emoji (for native GTK/Pango font fallback), GTK4 VTE 3.91, WebKitGTK 6.0, Soup 3, Bubblewrap, libseccomp and Git, plus Cairo
and GI development headers for the locked Python packages. PyGObject 3.54
requires **girepository-2.0** (not only the old girepository-1.0). See
[`scripts/install-bootstrap.sh`](../scripts/install-bootstrap.sh) for package names.
Read aloud uses Gradium's stock Phonon wheel on the CPU: Linux x86-64 needs an
**x86-64-v3** processor (including AVX2, FMA and F16C); Linux ARM64 has its own
wheel. An unsupported processor does not prevent using Learn, Create or Play.
Streaming Read aloud requires the core GStreamer typelib, the base/good
plugins and a working audio sink. On Ubuntu use `gir1.2-gstreamer-1.0`,
`gstreamer1.0-plugins-base` and `gstreamer1.0-plugins-good`; on Fedora use
`gstreamer1`, `gstreamer1-plugins-base` and `gstreamer1-plugins-good`.
Older installs without the direct components wait for the whole recording and
use GTK's GStreamer media backend (including WAV parsing). That backend is
`libgtk-4-media-gstreamer` on Ubuntu 24.04 and 25.04. In this compatibility
mode, GTK 4.22+ plays a memory stream directly; older supported GTK versions
use an anonymous RAM descriptor. If the audio device fails, Learn shows an
inline error rather than switching players mid-answer. `kid-agent --check`
verifies the speech bundle without synthesizing or opening an audio device.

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
[acceptance record](acceptance.md) for what has actually run. Keep WebKit's distro sandbox intact. Use either:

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
Kid Agent uses `uv` 0.11.8 or newer from PATH or `~/.local/bin`. If neither is suitable, it offers to download a pinned private copy from Astral as your normal user. Updates reuse that copy, and uninstall removes it without touching a shared `uv`. Press Return at a `[Y/n]` installer prompt to approve, or type `n` to cancel.
Afterward, open **Kid Agent** from the launcher or run `~/.local/bin/kid-agent`.
Choose either this installation or the Desktop_Files installation: they use the
same desktop ID and neither is supposed to adopt the other's files.

Choose **☰ → Settings → App updates → Update** to check GitHub while Kid Agent stays open. If a new version is available, finish any game, preview or draft and choose **Update and restart**. Kid Agent installs the latest official version and reopens when it’s ready. If the update fails, you can reopen and retry. There are no automatic update checks.

To uninstall, close Kid Agent, run `~/.local/bin/kid-agent-update --uninstall`, then press **Enter** to confirm or **Ctrl+C** to cancel. This removes the installed releases and runtimes but keeps your settings, saved games, artwork, and Pi.

Source-only releases reuse
the same dependency runtime; changed locks are built and checked in a separate
runtime before activation. The launcher, installed driver, selected and retained
releases are receipt-bound, and the updater refuses local modifications instead
of rewriting them. No automatic updates, no updates to Pi, no editable checkout
or runtime imports of sibling apps. Maintainer releases must preserve the
bootstrap driver's install/receipt contract; changing that contract requires a
new installer. **Upgrading from a standalone install that predates Read aloud:**
its driver safely refuses the larger archive with `Release archive too large.`;
the selected release, settings and games remain intact. Once the new release is
published, close Kid Agent, run `~/.local/bin/kid-agent-update --uninstall` with
its original XDG paths, then run the new bootstrap above. That route preserves
settings and games while switching to the new driver's 96 MiB archive limit.
Do not manually replace the installed driver or delete settings or games.

Standalone installations made with the icon-aware installer update the desktop icons on update and rollback. A version check does not change them. If an icon update is interrupted, close Kid Agent and run `~/.local/bin/kid-agent-update` to finish it. For an older installation that keeps showing the original icon, use the normal uninstall/reinstall route once to enable future icon updates; settings and games stay in place.

The standalone dispatcher uses the original, receipt-bound maintenance driver.
For a healthy installation made before the failed-update cleanup fix, use the
same normal uninstall/reinstall route to get the fixed driver; an ordinary
update does not replace it. The fixed driver removes verified new staging if a
reported error or catchable interruption leaves the old receipt selected. If
the new receipt was already selected, it keeps that release and retries the
receipt directory sync. This is not power-loss recovery: unknown staging or an
ambiguous receipt is left alone. Do not delete installation parent directories
as a repair.

## Model setup and online features

**Online features are on by default.** A model-backed activity still needs a
model selected for its role. Check that the account terms allow this use before
selecting a model; leave the role **Not selected** otherwise. No credentials ship
with the app. **Settings → General → Child age** adjusts the language and
examples for ages 8–12.

- Install an independently managed [Pi](https://github.com/earendil-works/pi),
  using the Node.js version it recommends. Kid Agent does not require a specific Pi version; it uses Pi’s model list and session features directly. Configure its model provider authentication
  normally. Kid Agent uses the existing trusted Pi credentials and a private run
  profile instead of loading global extensions/settings. Pi checks for `fd` and `rg`
  even in read-only sessions. Kid Agent reuses these helpers from Pi’s installed
  `bin` cache when available; Pi can also find `fd` (or `fdfind`) and `rg` on the
  launcher’s PATH. If missing, Pi warns rather than downloading at startup. In **Settings → Model settings**,
  choose the Tutor, Game planner and Game builder models you need, and set each
  model's **Reasoning effort** if it supports reasoning. Effort defaults to Off;
  Pi maps the requested effort to what the model supports. Click **Save** to
  apply changes to new sessions. A missing or unavailable model is not replaced
  automatically. Learn uses Wikipedia articles and Commons pictures without
  a separate switch, API key or extension. Older online switches no longer apply;
  existing age, model and effort choices are preserved.
- Opening Learn the first time or resetting it can automatically send one
  private starter request to the currently eligible Tutor. It includes age guidance
  and three locally picked subject-and-angle briefs, never the child's draft or conversation.
  Every starter screen draws from three different worlds and three different ways to wonder:
  origins, comparisons, predictions, or detective clues. Every three screens cover all nine
  worlds. The 108 reviewed subject cards are shuffled in memory and dealt once each before
  repeating. Each has its own offline question if the Tutor cannot supply that slot.
  The helper requests reasoning Off for that one call without changing the saved
  effort. It does not use evidence tools or show a Pi session. If no Tutor is
  selected, Pi is missing, or the request fails or reaches its 10-second deadline, Learn
  offers reviewed local questions. Those questions are available offline, but
  getting an answer requires selecting a Tutor model in Settings.
- When a child asks a question, the selected Tutor receives it at the saved
  reasoning effort. Wikipedia is the only external source for answer text;
  when no article is delivered, the Tutor can still explain from general knowledge.
  Follow-up pills come with the answer, not a separate request. Model services
  receive prompts, age guidance, and relevant game or evidence content; they may
  retain data and charge you. Wikimedia receives only short screened topics and
  ordinary connection data, not the child's age, full question, draft, answer,
  or history. Play remains offline.
- Kid Agent checks files in the most relevant consulted
  article, including its representative image, then may search Commons once.
  It shows one still image; enlarging it stays inside Kid Agent. If no suitable, credited image can
  be loaded, the area stays blank. Commons is not curated for
  children, and filtering is not a guarantee. **References** shows the file
  title, attribution, license and Commons file page. Images and duplicate
  checks stay in memory until the app closes, even if you choose **Start over**.

Settings (including any Games folder override) live in `$XDG_CONFIG_HOME/kid-agent`;
projects, ordinary source and retained versions are in the selected games folder,
which defaults to `$XDG_DATA_HOME/kid-agent/projects/`. Conversation and
build data are temporary; Learn image bytes are in memory. Keepers and settings
are not removed by maintenance. Installation state uses
`$XDG_STATE_HOME/kid-agent-install` (standard XDG defaults apply). This is a
household application, not a locked-down Linux account.

### Look at a game's local Git history

No terminal, account, or remote is needed to use Time machine. Git stores the
whole game and Play card in each version. The app-owned bare repository lives
beside `revisions/` at `<games-folder>/<game-id>/history.git`. To look, not edit:

```sh
git --git-dir=/path/to/history.git log --all --oneline --decorate
```

`main` is the version in use; tags `v1`, `v2`, and so on keep every approved
version reachable. A commit has `game/`, `card.json`, and a trailer with the
app's revision ID. For experiments, use `git clone --no-hardlinks
/path/to/history.git my-game-copy`; don't change refs, run Git cleanup, or
replace files in the app-owned repository. Local
Git history does not replace the retained, playable folders. Old projects show
**Earlier save** entries until an explicit commit or confirmed restore imports
that game's history. Those legacy save dates aren't known; Git uses the Unix epoch as a
placeholder. Browsing doesn't migrate games. If Git is missing or history is
damaged, Kid Agent can still play saved games; `kid-agent --check` checks for
local Git without installing anything.

The Game planner and Game builder (including GitHub imports) can consult library documentation through Context7 when `@upstash/context7-pi` is installed in the trusted Pi profile. Lookups are optional and not limited to Three.js. Context7 receives the lookup terms; the roles are instructed to ask generic technical questions rather than send a child's words or game files. Learn does not load Context7, and playing a game never needs it.

## Game compatibility

Use local HTML, CSS, SVG, JavaScript modules, Canvas 2D and local assets.

For fixed-resolution pixel art whose menus, HUD and controls fit an 800×600 viewport, include a root `kidagent-display.json` containing `{"profile":"pixel-art"}`. The player keeps WebKit at 800×600 and lets GTK scale and center it to fit the window. This avoids repainting a large browser surface for every sprite update. Existing imports from `js13kGames/blind-fear` use this presentation without needing a new revision. Other games keep their normal responsive viewport unless they opt in.
Where depth matters, the planner can choose bundled Three.js **r187**. A new
3D game gets the verified modules and MIT credit when building its preview.
This adds about 2.1 MB per saved revision; those files travel with the game in
**Files** and play offline without npm, a build step or a download. New 2D
builds don't get the bundle. The builder is asked to provide a playable
Canvas/DOM version with the same goal and controls if WebGL2 is unavailable.
Web Audio, WebGL/WebGL2 and local WebAssembly depend on the system/player;
test manually. WebGPU, proprietary codecs, CDN code, multiplayer services,
and arbitrary Chromium games are not supported promises. No game is marked
“agent tested.”
When `@agent-sh/computer-use-linux` is installed in the trusted Pi agent's `npm/node_modules`, both the Game planner and Game builder load it; Learn does not. The planner is prompted to proactively inspect and interact with the desktop and test small experiments. `open_prototype` opens or replaces a visible, disposable HTML prototype in the offline player even when no game exists. The window closes when planning finishes or stops. The builder can open a disposable staged game in the real player, inspect the UI, play, and revise before submitting. Without the extension, building, first saves and manual Try for saved-game edits still work. For planning and ordinary builds this is **full local desktop access**, not a player-only sandbox: the UI/gameplay scope is an instruction, and observed screen content may be sent to the selected model. GitHub imports use the restricted desktop path described above. Close sensitive windows before planning or building. Builder tests never count as the child's manual Try. General-purpose image generation/editing is not supported.

## Visual answers

Kid Agent includes the drawing extension and offline viewer. A normal app update is enough. Kid Agent uses its own copy of pi-openui for Tutor sessions and leaves any version in your Pi profile alone.

Check **Settings → Model settings → Visual answers**. Visuals require Pi 1.9.1 or newer and Node.js 22.18 or newer. Before offering visuals, the app draws a small test frame locally without contacting the Tutor.

Creating a visual makes a short follow-up request in the existing session with only the drawing tool enabled. This may incur provider charges; the Tutor’s layout is model-generated, so keep the original answer and references handy.

## Development and licenses

```sh
"$P" run KidAgent python -m unittest discover -s tests -v
KID_TEST_PI=1 "$P" run KidAgent python -m unittest discover -s tests -v
# On the local desktop with Linux Computer Use installed: synthetic staged game and loopback model
KID_TEST_DESKTOP_PI=1 "$P" run KidAgent python -m unittest tests.test_builder_desktop
# Opt-in live public requests about fixed test topics only:
KID_TEST_WIKIMEDIA=1 "$P" run KidAgent python -m unittest -v tests.test_search_live
# On the active local desktop; uses only fixture model and Wikimedia responses:
"$P" run KidAgent python -m tests.settings_acceptance
# Two temporary local replicas; use Back to games in both real offline players:
"$P" run KidAgent python -m tests.shared_library_acceptance
"$P" run KidAgent python -m tests.import_acceptance
"$P" run KidAgent python -m tests.conversation_acceptance
# Use a disposable project and fixture profile:
"$P" run KidAgent python -m tests.visual_acceptance
# Opt-in pinned public GitHub source + manual player check (disposable project):
"$P" run KidAgent python -m tests.import_1024_probe
# Also measure the Learn and Create breakpoints without forced window tiling:
KID_GTK_GEOMETRY=1 "$P" run KidAgent python -m tests.conversation_acceptance
# Native key and clipboard tests: use a disposable Xvfb display and private bus/runtime.
runtime=$(mktemp -d)
XDG_RUNTIME_DIR="$runtime" GDK_BACKEND=x11 KID_GTK_KEYS=1 KID_GTK_GEOMETRY=1 \
  xvfb-run -a dbus-run-session -- "$P" run KidAgent python -m unittest \
  tests.conversation_acceptance.ConversationAcceptance.test_native_paragraph_keys_plan_card_and_learn \
  tests.conversation_acceptance.ConversationAcceptance.test_prompt_clipboard_limit_selection_and_undo \
  tests.import_acceptance.ImportAcceptance.test_native_create_keys_never_import_a_link \
  tests.import_acceptance.ImportAcceptance.test_compact_geometry_and_keyboard_focus
"$P" run KidAgent python -m tests.gui_acceptance
"$P" run KidAgent python -m tests.player_probe
# Scripted first-preview scorecard; no model calls:
"$P" run KidAgent python -m tests.game_quality_probe action
"$P" run KidAgent python -m tests.game_quality_probe puzzle
"$P" run KidAgent python -m tests.game_quality_probe spatial
"$P" run KidAgent python -m tests.game_quality_probe audio
```

The application, icon and documentation use GPL-3.0-only (`LICENSE`). The
bundled Snake example is adapted from Steven Lambert’s **Basic Snake**, licensed
CC0-1.0. Its [upstream notice](../kid_agent/resources/starters/snake/UPSTREAM.txt)
and provenance are kept with the example project. The bundled cover and blank
game template are also dedicated CC0-1.0. Existing projects, including those
previously made from Basic Pong or Basic Snake, keep their own files and credit.
They aren't bulk-migrated.
Independent child creations do not receive this application's license. Bundled
The bundled Tutor extension and JavaScript viewer include [MIT-licensed pi-openui 0.5.0 code](../kid_agent/resources/vendor/pi-openui-0.5.0/LICENSE). To reproduce it, see `scripts/build_visual_viewer.py` (maintainers only).

Three.js r187 is MIT-licensed; see its [license](../kid_agent/resources/vendor/three-r187/LICENSE)
and [provenance and hashes](../kid_agent/resources/vendor/three-r187/UPSTREAM.txt).
Bundled [Phonon 40M English](../kid_agent/resources/vendor/phonon-40m-en/UPSTREAM.txt)
model files by Gradium are **CC BY-NC 4.0** (noncommercial use only). The Gradium
Zoey and Easton embeddings are **Apache-2.0**. The code license does not change.
The local bundle needs no Hugging Face login or connection at runtime. A maintainer
reproducing it needs approved access to the pinned 40M model and must keep any
credentials outside the source and app. Check the model terms before any redistribution.
Online Learn pictures may be copyrighted; see the credit and reuse terms in References.
