# First-release acceptance

Executed locally on **Home**, Ubuntu 26.04 / GNOME Wayland, managed Python
3.13.12, WebKitGTK 2.52, and Pi 1.7.0. Fedora, Ubuntu 24.04, ARM64 and other
hosts are targets, not acceptance results. No child data, remote computer,
real child-facing account, or paid model call was used.

| Check | Local result |
| --- | --- |
| Shell and offline Play | Narrow bottom and wide labeled header switchers observed. Checked dark, light with larger text, and high-contrast light with larger text. Space on a focused Learn example populated the question; Enter with online features off preserved it and explained settings. Snake turned with an arrow key; Pong's left paddle moved with W. Back/Escape returned to the originating card, and a forcibly stopped helper left the parent responsive and restored focus. |
| Learn and settings | GTK + real Pi VTE with a scripted loopback chat provider: question, source attribution, approved NASA photograph, follow-up, reset and image-failure text. A Pi session tab switch kept the draft and PID with read-only input and no provider request. The model appeared in the native settings picker. All six picture reference bytes/digests and decoded sizes checked locally. |
| Tavily adapter | Pi Web Access 0.48.0 against a loopback Tavily fixture: attributed bounded snippets, no results, quota, missing credentials and no fallback. Real interactive Pi PTY checks verified literal command-like text, the exact active tools, and Stop settling while a tool was still blocked. |
| Create | Real Pi planner and fresh workers against a loopback fixture; choices and exact approved plan, double activation refused, no pre-approval writes, blank and Snake remix previews. Both responded to Space with counter 0 → 1 and were kept in My games. Starter source unchanged. Unit cases additionally exercised failed Keep, retained-version restore, base edits and invalid files. |
| Player | Local CSS, JavaScript module import, Canvas 2D and WebGL2 contexts, Web Audio running after key interaction, successful local Wasm instantiation. Loopback HTTP fetch and external navigation blocked; listener received no requests. Socket restrictions including descendant inheritance and inherited-descriptor cleanup also tested. |
| Maintenance | Disposable HOME/XDG with synthetic Git history exercised install, no-op, source-only update, changed-lock runtime, active-use refusal, interrupted staging, dirty source and non-fast-forward refusal, offline failure, rollback, and uninstall. Game/art/settings sentinel bytes were unchanged. A second disposable history used the full app and real locked uv runtime: `--check` worked without Pi, a source-only release reused the runtime, a changed lock provisioned a second runtime, and the installed rollback/uninstall commands worked. The public URL cannot install until `main` is published. |
| Desktop integration | Staged `.desktop`, launcher and three icon formats validated. The maintained `project-env` environment was explicitly provisioned and the installed development launcher passed `--check`. The GNOME document portal mount ID stayed unchanged during desktop checks. |

The compass icon was observed at 32 and 64 pixels against the installed GNOME
Clocks, Disks, Loupe and Boxes masters and the official HIG examples; its
symbolic cutout was observed at 16 and 32 pixels in light/dark contexts. The
512px exported PNG had alpha and fully transparent corners.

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
GUI using the configured Fireworks DeepSeek Flash Tutor, High reasoning effort,
and Tavily. Each opened the running Pi session and then selected Answer
automatically. The first answer had sources and a credited NASA image; the
follow-up replaced it with its own sources and no picture. No parent settings,
model eligibility, or credentials were changed, and no app transcript was saved.
