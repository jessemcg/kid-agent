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

## Uninstall Kid Agent

Close Kid Agent, then run:

```bash
"$HOME/.local/bin/kid-agent-update" --uninstall
```

Press **Enter** once to uninstall, or **Ctrl+C** to cancel. This removes the installed releases and runtimes but keeps your settings, saved games, artwork, and Pi. To reinstall the current `main`, run the ordinary **Install** command again.

## Get started

Launch **Kid Agent** from your applications menu. Open **Play** to try Snake without setting anything up.

For Learn or Create, set up Pi with a provider that permits this use. In **Parent settings → Model settings**, choose a **Tutor** for questions or a **Game planner** and **Game builder** for making games, then choose **Save**.

Model providers receive submitted questions, game ideas, and relevant game files. AI usage may incur provider charges. Keep personal details out of prompts and close sensitive windows before planning or building: with desktop tools enabled, those roles can see and interact with the desktop.

[User and maintainer guide](docs/guide.md) · [Privacy and security](docs/security.md)

## Update

Open **☰ → Parent settings → App updates** and select **Update**. Kid Agent checks GitHub without closing. If a new version is available, finish your work and choose **Update and restart**. Your settings and saved games stay in place.

## License

Kid Agent is [GPL-3.0-only](LICENSE). Bundled assets have [separate terms](docs/guide.md#development-and-licenses), including a noncommercial license for the read-aloud model. The app’s license does not apply to games children create independently.
