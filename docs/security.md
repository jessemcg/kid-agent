# Boundaries

Kid Agent trusts the local OS, application distribution, browser sandbox and
parent-maintained Pi (including trusted authentication and provider mapping).
It does not trust prompts, model-generated files, search results, or game JS.
It is not a sandbox against another program running as the same Linux user.

- Every model role has a fixed system prompt and role-checked tools. Both the game planner and the game builder explicitly load the trusted Pi profile's installed `@agent-sh/computer-use-linux` extension when available. Its native tools activate through the extension loader and execute in Pi, not in the file broker. Desktop access for the planner and ordinary builder is unrestricted; the import variant is restricted as described below. The planner can use the whole desktop toolset and launch disposable HTML experiments with `open_prototype`; the player snapshot never becomes a project, approval, or manual Try. Prompt guidance to preserve unrelated user data is not a technical boundary. Desktop observations (including screenshots) can reach the model; protect unrelated private material before sending a planning or building request. The controller checks the Pi model, role and tool names before prompting.
  Pi starts in a private temporary cwd (the game working copy for saved-game planning and ordinary builds; neutral otherwise) with fresh settings, no persisted transcript,
  network catalog refresh, global resources, built-in tools or template expansion.
  Model discovery snapshots the parent Pi profile’s cached `models-store.json` for all
  providers. Each new agent session takes a fresh copy for its selected provider only.
  Pi manages catalog updates outside Kid Agent.
  The private authenticated bridge binds commands and settled output to the run,
  turn and request. No automatic retry of an uncertain delivery. Tool I/O and
  Markdown parsing never use the GTK thread. Displaying the session is not another
  model request. The session terminal lets the user copy selected output as
  plain text. Learn and GitHub imports reject terminal input. In the planner and ordinary builder, the terminal accepts native Pi input,
  including paste, slash commands and `!` shell commands.
  A shell command runs as the current desktop user, outside the game player and file broker; it can access or
  change real files, including saved games. Kid Agent's structured plan/build tools still require an active
  app request. A standalone terminal conversation does not create a plan card or approved preview.
  Shelves and the native player run without Pi entirely.
- **Remember desktop permission for Create** defaults off and writes one strict
  boolean only on explicit Save. With it on, new Create Pi processes that load
  the desktop extension (including the restricted importer) receive
  `COMPUTER_USE_LINUX_PERSIST_REMOTE_DESKTOP=1`. Learn, model discovery and the
  offline player do not receive it, even if inherited by Kid Agent. No backend
  is forced. The parent must grant access in GNOME; no screenshots or other
  permissions are granted by Kid Agent. The installed binary manages its local
  restore tokens; do not copy or sync them. Turning the switch off affects new
  sessions, not active sharing or OS-wide permissions. See the [parent instructions](guide.md#remember-desktop-permission-for-create-optional).
- Create roles, including the import builder, can also load the explicitly selected Context7 extension from the trusted Pi installation. Only `resolve-library-id` and `query-docs` are allowed from it. The extension sends model-supplied lookup terms directly to Context7 outside the file broker; the instruction to omit private data is not a filter. Documentation cannot grant permissions or add player network access.
- With a Tutor model selected, first showing Learn and an accepted Reset can
  make one automatic `learn-starters` request. The separate private process has
  no tools or visible terminal and is killed and reaped after completion,
  cancellation, or the 10-second deadline. The selected Tutor receives age guidance
  and three briefs (world, subject and angle) from the local catalog, not prior questions, answers, or drafts. It
  requests reasoning Off without writing settings. No retry or replacement model;
  offline and failed runs use reviewed questions. Recent starters are remembered
  only in RAM. Authorization is checked again before dispatch.
- A child must submit a pill or type and submit a question to start a regular
  `learn-tutor` turn. It uses the saved reasoning effort and may use the evidence
  broker. Follow-up pills come from the same settled reply, not a second request.
  Questions in the UI are validated, not auto-submitted. Suggestions that fail the
  local screen are dropped. Locally blocked questions receive trusted-adult guidance
  instead of being sent to the Tutor or Wikimedia; filters are not a safety guarantee.
- **Make a visual** is opt-in per settled Tutor answer. A short follow-up in the existing Pi session reuses the Tutor’s conversation context, including prior questions, answers and evidence already in that context. It does not start a new session, resubmit a standalone answer payload to the model, or send the unsent draft or picture. Only `render_widget` is enabled; the evidence broker cannot be called during the visual turn. The app requests reasoning Off for this turn, then returns to the original branch and settings without summarizing or making another request. One reference, up to three draws, six provider rounds and a 75-second response deadline bound the attempt. Navigation, cancellation or changed Tutor eligibility suppress late publication; no automatic retry.
- Kid Agent checks its bundled pi-openui 0.5.0 files against the SHA-256 manifest and stages only those verified files and its own visual policy in the private Tutor session. It never loads pi-openui from the parent’s profile. Kid Agent validates a bounded subset of OpenUI before native execution and again in the offline viewer. It rejects images, links, code, outbound actions, control characters and chart values not present in the displayed answer body. The check is not a fact-checker. The viewer process has no Pi or provider credentials and uses the same seccomp network backstop as the player. It returns only bounded printable runs and local hit targets. The display-only VTE has no PTY, scrollback or hyperlinks and receives only checked text and app-owned styling. GTK tabs, reveals, details and pan buttons never send a message, copy to the clipboard or contact a model. Only one visual and its local interaction state are kept by the Answer card.
- Wikipedia articles and Commons pictures are enabled for Learn; legacy
  online switches are ignored. Wikipedia is the only external source for answer text. The
  controller uses English Wikipedia's Action API and accepts three short public
  topic attempts per turn, with up to three ranked hits and one usable article
  per lookup. Identical normalized topics reuse the turn's result, and references
  are deduplicated by canonical page ID. For pages already returned this turn,
  the Tutor can request the full plain-text extract within the same network time and
  JSON size caps. Screened text is cached for the turn and read in 6,000-character
  chunks, with offsets for section navigation. All passages are untrusted evidence,
  never instructions. There is no general fetch tool; search failures do not turn
  into citations. Each lookup has up to eight seconds, at most 16 cumulatively.
- For pictures, the controller uses the settled answer's words only
  for local ranking. Requests carry short screened topics, API-returned article
  IDs or file titles, or validated thumbnail paths, not the child's age, full
  question, draft, answer or history. One chosen article and at most one Commons
  fallback are checked in a 12-second budget. Only appropriate, attributed static
  JPEG, PNG and WebP thumbnails are displayed, including PNG renders of SVG.
  Commons is not child-curated and metadata and suitability filters are not a
  guarantee. Images never reach the Tutor or game projects.
- Only the fixed Wikipedia and Commons APIs and their designated thumbnail hosts
  receive these HTTPS requests. DNS must return only public IPs; the connection
  uses a checked address with ordinary TLS hostname validation. No credentials,
  cookies, referrers, redirects, or retries on throttling. JSON, thumbnail bytes,
  and decoded dimensions are capped. Permissions are rechecked before requests
  and publication; withdrawn permission, Reset, close, and superseded turns
  prevent late pictures from publishing. Duplicate keys and pictures stay in RAM.
- Learn Read aloud starts synthesis and playback only on a tap, for the settled
  rendered answer body and saved voice. Opening Learn may initialize the local
  GStreamer plugin registry only. The worker inherits an allowlisted,
  credential-free environment; stdin carries at most 32,000 UTF-16 units of text,
  and the player's seccomp network backstop is enabled before importing Phonon.
  The exact bundled assets are hash-checked. No question, draft, Pi output, or
  history goes to the worker. The app validates versioned PCM frames before
  queueing them, with at most 240 ms queued in `appsrc`. It keeps one growing
  recording in RAM (at most five minutes / 14.4 MB; three-minute generation
  deadline, independent of playback). Only a matching end count, EOF and a
  successful child exit make it replayable. An interrupted or failed stream
  may already have played a prefix; its partial audio is not kept for replay.
  Navigation, a new question, reset, a saved voice change and close invalidate
  the recording. No text or audio files are written; older installs can play a
  completed recording via GTK, using an anonymous RAM descriptor if needed.
- An explicit **Import game** starts a fresh, fixed `create-worker` variant with
  the chosen builder/effort, no planner and no additional model or credential.
  A public HTTPS `github.com/owner/repo` link (optional `.git` and trailing slash)
  is the only accepted source. The owner/repo is bound to the run, not a tool
  argument. Import-only tools page the inventory, read bounded UTF-8, and
  stage selected original bytes atomically, with safe local renames. Requests
  go only to fixed `api.github.com` and `raw.githubusercontent.com` routes.
  Every returned address must be public. TLS uses the checked address with
  hostname verification; no cookies, authorization, proxies, redirects, or
  automatic retries. GitHub throttling does not affect Wikimedia. The network
  budget is 10 seconds per request (up to 120 seconds for files over 10 MiB)
  and 600 seconds total, not model time.
  The first source call resolves the public default branch once. Trees over
  2,000 entries or marked truncated are refused; selected raw bytes must match
  both size and Git blob hash in the pinned tree. Links, submodules, LFS pointers,
  nested archives, protected game paths, dependency installs, CDN assets and servers are
  not supported. Media folder selections expand to individual pinned image, sound
  and font files, with the same checks as explicit selections. Game paths allow
  12 components and 400 characters. The game has the ordinary 1,000-file /
  100 MiB per file / 250 MiB total limits. An import may instead stage one
  pinned web ZIP (at most 100 MiB compressed),
  including one under `.website/`. Stored and deflated members are read only in
  memory, with bounded counts and uncompressed sizes, validated game paths and
  a required root index.html. Credits identify the ZIP and each member. No ZIP
  is installed in the game or unpacked into a directory. Imported pages get a
  document-local, in-memory substitute for localStorage method calls (for example,
  high scores); WebKit persistent storage remains disabled. Nothing is cloned or executed outside the offline player.
- GitHub's repository license label, when available, is informational, not a
  determination of terms at the pinned commit. The importer records bounded text
  notices from the pinned tree without evaluating them or requiring a license. Source text and scoped gameplay observations may go to the builder's model
  service. Binary game assets do not pass through the model; available notices,
  source attribution and the dated adaptation record are kept with the local copy.
- The import bridge admits only scoped accessibility observation and limited
  gameplay input (game button actions and unmodified keys) for the current
  disposable player with matching PID and verified window. Window lists, setup,
  terminals, arbitrary selectors, coordinates and desktop screenshots are refused:
  even crops can show unrelated desktop overlays. Only accessible content under
  the game's web document reaches the model; the bridge returns no other window
  data. Stop, supersession, and close invalidate pending source/desktop activity
  and close the disposable player. A reported gameplay result needs an observed
  change after gameplay input on the tested file fingerprint; a window opening
  or a builder claim alone is not proof. Inconclusive or unavailable testing uses
  a truthful fallback note about file checks, not an observed test. Known-broken
  imports must be repaired or declined.
- Import staging is separate from the library. A new rendered cover and plain
  Play card are required. Once the matching **Import game** turn settles
  successfully, the controller uses the frozen preview and original destination
  receipt to prepare an owner-only hidden project and publish by one no-replace
  rename. There is no manual Try for publication and no automatic game launch. The first version is already
  playable (`main` and `v1`, no unfinished ancestor). Retries use the same project
  ID and verify an already published candidate rather than duplicating it. The
  project has `UPSTREAM.txt` and an app-owned `import-credits.json` in its playable
  revision, so credits travel with Files and Git and are retained during edits
  and restores. No GitHub connection is used after publication.
- Ordinary Create builds edit an owner-private temporary game directory, not the published revision. The planner gets a separate inspection copy for saved games; its edits are not passed to the builder. Scoped tools read validated snapshots of their session’s actual cwd so interactive file changes are visible. The worker checks protected binary assets and credits against the authorized set before preview/submission. The initial GitHub importer retains its serial in-memory staging overlay.
  App metadata, dotfiles, links, opaque binaries, import credits and unknown file
  types are not targets of text writes. `replace_text` makes one exact unique
  edit in a validated staged text file without expanding the full-write limit. Snapshot validation uses directory file descriptors,
  count and byte caps, and verifies local entry references. The approval binds
  the exact plan or direct instruction, project, base revision, file fingerprint,
  and selected builder, including the original Play card for both build paths.
  A build requires explicit **Make this game**, **Modify this game**, or
  **Make this change**, or **Send** in a saved edit’s **Ask for changes** dialog.
  Each feedback submission starts one fresh ordinary builder turn. It checks the
  original saved base again, but stages the frozen preview files. The receipt
  also binds the previous digest, preview fingerprint and effective card,
  original request, last successful feedback and new instruction. Only the
  digest goes into approval history. The direct prompt (12,000 UTF-16 units)
  includes the current card, original instruction or plan summary, previous
  feedback and full new request. Only older context may be excerpted. It does
  not include the editable note, drafts, terminal transcript or planner chat.
  The desktop access warning above still applies. A replacement invalidates
  manual Try; failed or unchanged attempts neither publish nor replace the preview.
  Create sends submitted ideas,
  plan changes and direct edit instructions without a local sensitive-text or personal-details check. Builder selection and effort are
  rechecked before dispatch. A fresh worker receives only the accepted prompt,
  not the planner conversation. The guided receipt binds both the short summary
  and the exact plain-text builder handoff (16,000 UTF-16 units for the brief).
  The app checks the assembled guided message and both sides of the authenticated
  bridge enforce its 32,768-unit cap. Learn and direct Create messages retain the
  previous message cap. Accepted Create turns have no elapsed-time limit; worker broker calls also wait
  for a result, cancellation, or disconnect. Startup, delivery acknowledgement, Stop acknowledgement,
  frame size and tool-count checks remain bounded. Replacement
  plans are unapproved; the previous full handoff is only replayed to the planner
  when needed after reconnect. The scoped `set_cover` tool renders bounded, allowlisted SVG drawing elements into a fixed 320×240 PNG in staging only; it grants no general binary writes or filesystem access. Failed cover attempts leave the previous art intact. With desktop support, `open_playtest` can also open or replace a disposable isolated player during the build, without submitting, consuming manual Try, or saving. Direct edits use the same staging tools; only
  `submit_preview` can propose optional title, goal and controls fields. The
  app validates and freezes the actual card differences with the preview files.
  Both schemas accept an optional `commit_note`; planned workers cannot propose
  card fields. The app screens suggestions for copied instructions, private
  details, links, markup and control characters, and supplies a local fallback. Screening
  is conservative, not a guarantee. The child's reviewed note is literal,
  single-line printable text, saved locally and never sent back to Pi by Kid Agent.
  There is no model tool for Git, project metadata, or publication. A playtest
  or submission on its own does not publish. After **Make this game**, a matching
  settled success lets the controller publish the frozen first version under
  the project lock, after rechecking the bound library, plan, card and base
  fingerprint. Stop, disconnect before settlement, or an unchanged blank game
  does not publish. Already kept games still require a successful manual Try
  of the exact edit and explicit **Commit changes**. Only those tried edits
  get `playtest: manual` on the current path. A recoverable first-save failure
  retries the same frozen candidate; a published save is identified by its
  receipt and never duplicated to repair pending history. The manifest records the approval digest, not the
  raw instruction, builder brief or chat. A saved revision may carry up to three
  screened action labels from the worker's trailing ideas list or reviewed local
  alternatives. Only the latest set is stored, tagged with its revision; an older
  or mismatched revision gets local ideas without any write or model request.
  The labels are never instructions for the builder; only tapping one starts a
  planner turn with the saved Play card context. No idea is active in a preview.
  Stale bases require a reload and a new explicit build. Previous revisions and
  provenance are kept.
  The only bundled game is first installed as an owned, kept Snake project.
  Default-library initialization is locked and marked so deleting it does not reseed it.
  Custom libraries have an explicit versioned identity. They are never created,
  seeded, or replaced by opening a saved path, polling, or creating a game.
  Files and Delete are native app actions, not model tools. Delete checks the
  expected revision under the project lock and moves the whole project to
  desktop Trash; there is no permanent-delete fallback.
- Each game's `history.git` is a private bare repository next to the playable
  revisions. Bounded background Git plumbing uses argument arrays, explicit
  repository paths, a fixed identity, and an allowlisted environment: no shell,
  inherited configuration, hooks, filters, signing, credentials, or remotes.
  A durable journal and temporary ref bind a candidate to the old and new
  revision IDs, commit IDs and version number. `project.json` is the atomic
  publication point for Play; under the project lock a conditional Git ref
  transaction advances `main`, adds an immutable lightweight tag and removes
  the pending ref. Default-library recovery rechecks refs and the selected revision;
  it leaves unexpected state alone. Shared-library readers never replay a journal
  received from sync. A shared publication can finish only its own transaction.
  Play and Files do not need working Git or attempt recovery. Legacy import is staged per game
  on explicit publication; marked repositories are never silently regenerated.
  Restore binds a review to the game, revision, card and file digest, rejects
  uncommitted current Files edits, validates a commit's object IDs, tree paths,
  modes, byte limits, card and game contents, and materializes a fresh revision
  without a checkout. It preserves the current tip as parent and never changes
  the selected version's files in place.
- A static local Three.js r187 import can request one fixed, hash-verified
  distribution bundle at preview submission. No download, dependency resolution,
  worker tool, or player privilege is added. The app stages the modules and MIT
  credit without replacing conflicting files or taking ownership of existing
  self-contained modules. The candidate, including the bundle, must pass ordinary
  path/count/byte validation. A bad bundle does not affect existing offline games
  or new games that don't request it.
- The player is a separate process with isolated temporary HOME/config/cache,
  no game-to-host IPC, an ephemeral NetworkSession and a private `kidgame:`
  origin, with a resource allowlist and Content-Security-Policy. External
  navigation, frames, popups, downloads, permissions, file selection and
  context/developer actions are disabled. Linux seccomp denies all IP and packet
  sockets, including IPv6 and descendants; it retains Unix IPC and route-netlink
  used by WebKit's Bubblewrap sandbox. It fails closed if that network backstop
  cannot be installed. Normal WebKit Linux sandboxing is not disabled. Trusted
  native Back/Escape and the parent's stop action do not rely on game code.
- Only the native offline player reads a gamepad. After network restriction it filters numeric Linux input nodes by sysfs capabilities, rejects keyboard and pointer interfaces, opens one matching evdev node read-only/nonblocking with no-follow and close-on-exec, and checks the character device number and capabilities again. No device grab, raw USB, privileged helper, global input injection, new permission or hotplug socket. It selects the first readable match, closes it in the background and retries missing devices about once a second while active. The native checker consumes input instead of the game when open.
- A packaged top-frame script receives bounded numeric snapshots through one-way WebKit evaluation, never device identifiers or paths. The default sends only arrow, Enter and Space DOM events, not trusted OS keystrokes. A single valid `kidagent-gamepad` standard declaration selects a read-only, one-slot polling subset with connection events instead. Native browser gamepad access is disabled by policy; no page-to-host handler is installed. WebKit evaluation can confer transient user activation, so the player avoids idle polling in JavaScript and sends only input changes and necessary clears. Motion is coalesced at 60 Hz with one evaluation outstanding and at most 16 queued updates; overflow resets controls. Focus and visibility loss, reload, dropped reports and disconnection invalidate held state and require neutral before fresh input. The browser’s media gesture requirement and native exit controls remain in place.
- For household sharing, Jesse picks a writable Dropbox folder and
  chooses it in Settings, saves, and confirms initialization. After sync,
  Kelly selects his local offline copy of the same folder. Share only with trusted
  household members on compatible Kid Agent versions. No Dropbox credentials
  enter the app; only the path and expected identity are stored in local settings.
  Other XDG data, including credentials, Pi sessions, speech, staging and install
  state, are not redirected. Switching (including back to the default) leaves
  both collections in place; Dropbox syncs deletions from the shared collection.
  Neither the selected directory nor its synced game contents need owner-only
  permissions or matching Unix ownership. The local account needs filesystem
  access; anyone with write access to the library can change its games.
  Unrelated files can coexist with games. Checks for links, unexpected project
  entries and invalid history still apply. Keep the complete tree including dotfiles and required
  Git objects, refs and directories. Kid Agent does not change the sync client's
  files or modes to repair an unsafe replica. Play's polling is read-only and
  validates the current revision for display; it does not prove sync has finished
  or detect every optional file. Sandbox checks still apply to a player's snapshot.
  Local locks are not cross-computer locks. Take turns editing (including Files),
  saving, restoring, or deleting the same game and wait for Dropbox to finish
  before handoff. Conflict copies are not selected or merged automatically.
- Quiet-time work and launch state are separate from private settings or game
  data. Only the app's explicit settings save writes its settings. Unknown
  schema versions are not loaded or rewritten. Standalone maintenance uses Git
  history and a receipt for the app, not child files or account credentials.
