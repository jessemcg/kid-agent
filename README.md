# Kid Agent

<img src="kid_agent/resources/icons/com.mcglaw.KidAgent.svg" alt="Kid Agent icon" width="128" align="right">

A Linux desktop app for kids to explore questions and make their own games.
Learn and Create use the [Pi coding agent](https://github.com/earendil-works/pi/tree/main/packages/coding-agent). Playing a saved game is offline and needs no AI account.

- **Learn:** Ask a question, explore a follow-up, or listen to the answer. Open **References** to see the sources.
- **Create:** Describe a game, review the plan, and try it before you save. You can also import a small web game from GitHub.
- **Play:** Start with Snake or pick a game you made. Choose **Modify** to change it or **Time machine** in the editor to bring back an earlier version.

## Install

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first. The installer targets Ubuntu and Fedora.
Once Kid Agent is published, with `curl` installed, run as your normal user—not with sudo:

```bash
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh | bash
```

The installer asks before installing missing system packages. Pi is installed separately.

## Get started

Launch **Kid Agent** from your applications menu. Open **Play** to try Snake without setting anything up.

For Learn or Create, set up Pi with a provider that permits this use. In **Parent settings → Model settings**, choose a **Tutor** for questions or a **Game planner** and **Game builder** for making games, then choose **Save**.

Model providers receive submitted questions, game ideas, and relevant game files. AI usage may incur provider charges. Keep personal details out of prompts and close sensitive windows before planning or building: with desktop tools enabled, those roles can see and interact with the desktop.

[User and maintainer guide](docs/guide.md) · [Privacy and security](docs/security.md)

## Update or uninstall

Close Kid Agent, then run `~/.local/bin/kid-agent-update` to update a standalone installation. To uninstall instead, run `~/.local/bin/kid-agent-update --uninstall`. Both keep your settings and saved games.

## License

Kid Agent is [GPL-3.0-only](LICENSE). Bundled assets have [separate terms](docs/guide.md#development-and-licenses), including a noncommercial license for the read-aloud model. The app’s license does not apply to games children create independently.
