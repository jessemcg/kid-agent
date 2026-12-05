# Kid Agent

<img src="kid_agent/resources/icons/com.mcglaw.KidAgent.svg" alt="Kid Agent icon" width="128" align="right">

A Linux desktop app for kids to explore questions and make their own games.
Learn and Create use the [Pi coding agent](https://github.com/earendil-works/pi/tree/main/packages/coding-agent). Playing a saved game is offline and needs no AI account.

- **Learn:** Ask a question, explore a follow-up, or listen to the answer. Open **References** to see the sources.
- **Create:** Describe a game, review the plan, and try it before you save. You can also import a small web game from GitHub.
- **Play:** Start with Snake or pick a game you made. Choose **Modify** to change it or **Time machine** in the editor to bring back an earlier version.

## Install

On supported Ubuntu and Fedora releases, run this in a terminal as your normal user—not with sudo:

```bash
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh | bash
```

The installer asks before installing missing system packages. If it can’t find a compatible `uv`, it offers to download a private copy for Kid Agent without sudo or PATH changes. Press **Return** to approve an installer prompt or type **n** to cancel. Pi is installed separately.

## Resume or uninstall

### Resume installation

If installation stopped at a prerequisite such as WebKit or `uv`, rerun the installer. It skips system packages that are already installed:

```bash
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh | bash
```

There is no separate `--resume` flag. If the installer reports an interrupted installation it doesn’t own, it stops rather than overwriting those files.

### Uninstall Kid Agent

Close Kid Agent, then run:

```bash
"$HOME/.local/bin/kid-agent-update" --uninstall
```

This keeps your settings, saved games, artwork, and Pi installation.

## Get started

Launch **Kid Agent** from your applications menu. Open **Play** to try Snake without setting anything up.

For Learn or Create, set up Pi with a provider that permits this use. In **Parent settings → Model settings**, choose a **Tutor** for questions or a **Game planner** and **Game builder** for making games, then choose **Save**.

Model providers receive submitted questions, game ideas, and relevant game files. AI usage may incur provider charges. Keep personal details out of prompts and close sensitive windows before planning or building: with desktop tools enabled, those roles can see and interact with the desktop.

[User and maintainer guide](docs/guide.md) · [Privacy and security](docs/security.md)

## Update

Open **☰ → Parent settings**, select **Update Kid Agent…**, then choose **Update and restart**. Kid Agent checks GitHub only when you ask. Your settings and saved games stay in place.

If you don’t see the button yet, close Kid Agent and run:

```bash
"$HOME/.local/bin/kid-agent-update"
```

## License

Kid Agent is [GPL-3.0-only](LICENSE). Bundled assets have [separate terms](docs/guide.md#development-and-licenses), including a noncommercial license for the read-aloud model. The app’s license does not apply to games children create independently.
