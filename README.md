# Kid Agent

<img src="kid_agent/resources/icons/com.mcglaw.KidAgent.svg" alt="Pixel Pal, a smiling kid with brown hair and blue glasses" width="128" align="right">

A Linux desktop app for kids to explore questions and make their own games.
Learn and Create use the [Pi coding agent](https://github.com/earendil-works/pi/tree/main/packages/coding-agent). Playing a saved game is offline and needs no AI account.

- **Learn:** Ask a question, explore a follow-up, listen to the answer, or turn it into an interactive visual. Open **References** to see the sources.
- **Create:** Describe a game and review the plan. **Make this game** saves the finished game, with music and sound effects, as **Version 1** in **Play**. You can also use **Import game** to save a small web game from GitHub, keeping its original sound or silence.
- **Play:** Start with Snake or pick a game you made. New games are ready to play but never launch on their own. Choose **Modify**, then **Try it** and **Commit changes** to keep an edit. Use **Time machine** in the editor to bring back an earlier version.

## Install

On supported Ubuntu and Fedora releases, run this in a terminal as your normal user—not with sudo:

```bash
curl -fsSL https://raw.githubusercontent.com/jessemcg/kid-agent/main/scripts/install-bootstrap.sh | bash
```

The installer asks before installing missing system packages. If it can’t find a compatible `uv`, it offers to download a private copy for Kid Agent without sudo or PATH changes. Press **Return** to approve an installer prompt or type **n** to cancel. Pi is installed separately. If Pi is already available, the installer can optionally set up **Make a visual** in your normal Pi profile. Only an explicit **y** or **yes** accepts that offer.

## Uninstall Kid Agent

Close Kid Agent, then run:

```bash
"$HOME/.local/bin/kid-agent-update" --uninstall
```

Press **Enter** once to uninstall, or **Ctrl+C** to cancel. This removes the installed releases and runtimes but keeps your settings, saved games, artwork, and Pi. To reinstall the current `main`, run the ordinary **Install** command again.

## Get started

Launch **Kid Agent** from your applications menu. Open **Play** to try Snake without setting anything up.

For Learn or Create, set up Pi with a provider that permits this use. In **Settings → Model settings**, choose a **Tutor** for questions or a **Game planner** and **Game builder** for making games, then choose **Save**.

For visual answers, use **Settings → Model settings** to check availability. If pi-openui isn’t installed, run `pi install npm:pi-openui@0.5.0` as your normal user. This adds the extension to normal Pi too. An ordinary Kid Agent update plus this optional setup is enough; no reinstall or new model assignment. If you already have a different pi-openui version, Kid Agent leaves it alone.

Model providers receive submitted questions, game ideas, and relevant game files. **Make a visual** asks the Tutor in the same conversation to show its last answer with pi-openui. It uses the existing context without searching again. Exploring or reopening the visual is local and does not contact the model. AI usage may incur provider charges. Keep personal details out of prompts and close sensitive windows before planning or building: with desktop tools enabled, those roles can see and interact with the desktop. The optional **Remember desktop permission for Create** setting is off by default and only asks GNOME to remember permission a parent grants.

[User and maintainer guide](docs/guide.md) · [Privacy and security](docs/security.md)

## Update

Open **☰ → Settings → App updates** and select **Update**. Kid Agent checks GitHub without closing. If a new version is available, finish your work and choose **Update and restart**. Your settings and saved games stay in place.

## License

Kid Agent is [GPL-3.0-only](LICENSE). Bundled assets have [separate terms](docs/guide.md#development-and-licenses), including a noncommercial license for the read-aloud model. The app’s license does not apply to games children create independently.
