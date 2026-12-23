# cmux-screen

A Claude Code plugin that lets Claude use your [cmux](https://cmux.com) screen. You keep typing in the chat, and what you need to look at appears beside it.

- **Side pane.** Claude opens the file, page, artifact, image or spreadsheet that the current step needs, in one pane next to the chat, and clears it away when the subject changes. It never closes a tab that it did not open.
- **Forks and new chats in their own pane.** `/fork` gets a pane by itself. Ask for "a new chat for the tests" and Claude opens one beside this chat, with a prompt that holds what it needs.
- **Questions in bites.** When Claude has three or more questions, it opens a form beside the chat instead of a list in it: one question at a time, number keys to answer, "You choose" when you don't care. Press Send and Claude carries on. The form is in the language you write in. The skill is called `lokma`, Turkish for a bite.
- **One page with all sessions.** A pinned workspace, "Sessions", lists every running Claude chat: who waits for you, where the work stands, what it made. Click a chat to go there. Off until you ask for it.
- **Reminders.** "Remind me at 14:30 to call the bank" becomes a cmux notification.

Nothing takes the keyboard focus unless you ask to go somewhere.

## Requirements

- macOS. cmux runs nowhere else.
- [cmux](https://cmux.com), tested with 0.65.2. Outside cmux the plugin stays quiet.
- Claude Code in the terminal, tested with 2.1.357.
- `python3`, version 3.9 or newer. The one from Apple's command line tools is enough. No packages to install.
- For the sessions page: cmux's Claude integration and its Custom Sidebars (Settings → Custom Sidebars). Both are on by default.

## Install

In a Claude Code session:

```
/plugin install cmux-screen --marketplace yasinkaanacar/cmux-screen
```

Answer `y` to add the marketplace, then choose a scope. Or from a shell:

```sh
claude plugin install cmux-screen --marketplace yasinkaanacar/cmux-screen
```

Start a new chat inside cmux afterwards. Chats that were already open don't have the plugin yet.

## Use

Just ask. Some examples:

| You say | What happens |
| --- | --- |
| "Show me the report" | It opens beside the chat |
| "Make it bigger", "clean up my screen" | The pane grows, or the tabs that Claude opened close |
| `/fork try it with SQLite` | The fork opens in its own pane |
| "Open a new chat for the docs" | A fresh chat with its own prompt, next to this one |
| "Ask me what you need to know" | A short form opens beside the chat, and Claude goes on when you send it |
| "Show my sessions" | The sessions page is made and opened |
| "What did the other chat say?" | Claude reads the last turns of that chat |
| "Remind me tomorrow at 9 to check the deploy" | A cmux notification at that time |
| "Stop the reminders", "switch the board off" | The background helper ends and stays off |

Claude also shows things without being asked, for example a document it has just written. That is the point of the plugin. If you don't want it, say so in your `CLAUDE.md`.

## What it reads, writes and runs

The plugin sends nothing over the network. A form is a page that a script on your Mac serves to your Mac only (`127.0.0.1`, with a secret in the address), until you send it. Pages that Claude shows are loaded by cmux's own browser. What Claude reads with the plugin becomes part of that chat, like any other file it reads.

**Reads**

- The layout of your cmux windows, and cmux's lists of running and closed chats, through the `cmux` command.
- `~/.claude/jobs`, to find the fork that you have just made, and one flag in `~/.claude.json`: whether you trust the folder of a new chat.
- For the sessions page, or when Claude lists or reads other chats: `~/.claude/sessions` and the transcripts in `~/.claude/projects`. These are all your Claude chats on this Mac, not only those of the current project. Text that looks like a key or password is masked, but no filter finds everything.

**Writes**

- `~/.local/state/cmux-screen/`: which tabs it opened, your reminders, the forms with your answers and the files you dropped in them, and, while the sessions page is on, a log with a line per event in each chat. Nothing in it is deleted by itself. Only your user can open this folder.
- `~/.config/cmux/sidebars/claude-sessions.js`: the sessions page, with short pieces of your chats in it. Don't share or commit this file.

**Runs**

- Two short scripts at the start of each chat. They tell Claude about open reminders and start the helpers below if they are needed.
- A reminder helper, only while there are open reminders. It checks every 20 seconds and ends when cmux quits. A reminder that was missed rings when the next Claude chat starts in cmux, with the time it was due.
- A helper for the sessions page, only after you asked for the page. It ends when cmux quits.
- In a forked chat it corrects three environment variables (`CMUX_SURFACE_ID`, `CMUX_PANEL_ID`, `CMUX_WORKSPACE_ID`), so that the fork knows its own pane.

If you set `CLAUDE_CONFIG_DIR`, the plugin reads that folder instead of `~/.claude`.

## Uninstall

1. Ask Claude to "switch off the board and the reminders", and unpin and close the "Sessions" workspace if you have it.
2. Uninstall:

   ```sh
   claude plugin uninstall cmux-screen@cmux-screen
   claude plugin marketplace remove cmux-screen
   ```

3. Remove what it kept. This deletes your open reminders and the forms with your answers too:

   ```sh
   rm -r ~/.local/state/cmux-screen
   rm -f ~/.config/cmux/sidebars/claude-sessions.js
   ```

## Good to know

- The sessions page reads files that Claude Code and cmux don't document. An update of either can break it until the plugin follows.
- After a plugin update the sessions page stands still until the next Claude chat starts. The reminder helper keeps its old version until cmux restarts.

## Development

```sh
claude plugin validate . --profile directory
claude plugin test .
for t in tests/test_*.py; do python3 "$t"; done
claude --plugin-dir .        # try it in one session, inside cmux
```

The tests need no cmux, keep their state in a temporary folder and leave your screen alone.

## License

[MIT](LICENSE). Not affiliated with cmux or Anthropic.
