# Boundaries

Kid Agent trusts the local OS, application distribution, browser sandbox and
parent-maintained Pi (including trusted authentication and provider mapping).
It does not trust prompts, model-generated files, search results, or game JS.
It is not a sandbox against another program running as the same Linux user.

- Every model role has a fixed system prompt and exact registered/active tool
  set. The controller checks the Pi model, role and tool names before prompting.
  Pi starts in a neutral temp cwd with fresh settings, no persisted transcript,
  startup catalog activity, global resources, built-in tools or template expansion.
  The private authenticated bridge binds commands and settled output to the run,
  turn and request. No automatic retry of an uncertain delivery. Tool I/O and
  Markdown parsing never use the GTK thread. Displaying the session is not another
  model request. Shelves and the native player run without Pi entirely.
- With an eligible Tutor enabled, first showing Learn and an accepted Reset can
  make one automatic `learn-starters` request. The separate private process has
  no tools or visible terminal and is killed and reaped after completion,
  cancellation, or the 10-second deadline. The selected Tutor receives age guidance
  and three locally picked themes, not prior questions, answers, or drafts. It
  requests reasoning Off without writing settings. No retry or replacement model;
  offline and failed runs use reviewed questions. Recent starters are remembered
  only in RAM. Authorization is checked again before dispatch.
- A child must submit a pill or type and submit a question to start a regular
  `learn-tutor` turn. It uses the saved reasoning effort and may use the evidence
  broker. Follow-up pills come from the same settled reply, not a second request.
  Questions in the UI are validated, not auto-submitted. Suggestions that fail the
  local screen are dropped. Locally blocked questions receive trusted-adult guidance
  instead of being sent to the Tutor or Tavily; filters are not a safety guarantee.
- Tavily uses a bounded MCP adapter (two short queries, at most five entries each).
  Stored snippets are requested only by the controller from that call's response
  ID. Text is evidence; no full webpage tool is exposed. Search failures do not
  turn into citations. Images are vetted HTTPS origin/path references with fixed
  digests, MIME, size and decoded dimensions, no redirects. A relevant picture
  may be missing. Neither model prompts nor game source receive binary Learn art.
- Scoped worker tools edit a serial in-memory staging overlay, not a checkout.
  App metadata, dotfiles, links, opaque binaries and unknown file types are not
  targets of text writes. Snapshot validation uses directory file descriptors,
  count and byte caps, and verifies local entry references. The approval binds
  the exact plan, project, base revision, file fingerprint and worker model.
  Previews are disposable player snapshots; Keep checks the base again and
  publishes a new revision atomically. Previous files are never overwritten.
- The player is a separate process with isolated temporary HOME/config/cache,
  no game-to-host IPC, an ephemeral NetworkSession and a private `kidgame:`
  origin, with a resource allowlist and Content-Security-Policy. External
  navigation, frames, popups, downloads, permissions, file selection and
  context/developer actions are disabled. Linux seccomp denies all IP and packet
  sockets, including IPv6 and descendants; it retains Unix IPC and route-netlink
  used by WebKit's Bubblewrap sandbox. It fails closed if that network backstop
  cannot be installed. Normal WebKit Linux sandboxing is not disabled. Trusted
  native Back/Escape and the parent's stop action do not rely on game code.
- Quiet-time work and launch state are separate from private settings or game
  data. Only the app's explicit settings save writes its settings. Unknown
  schema versions are not loaded or rewritten. Standalone maintenance uses Git
  history and a receipt for the app, not child files or account credentials.
