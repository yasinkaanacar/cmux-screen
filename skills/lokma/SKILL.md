---
name: lokma
description: Ask the user several questions, or collect data from them, in a calm form beside the chat, one question at a time, and carry on by yourself when they send it. Use it whenever you have three or more questions, need facts, files, choices or an order of priorities from the user, are about to write a list of open questions, or start work whose brief has gaps. Also when the user says "ask me", "form", "lokma", "I'm overwhelmed", or wants to answer at their own pace. Not for a single quick question, and not in subagents or background runs.
---

# lokma: questions in bites

Lokma is Turkish for a bite. The user reads one question at a time in the side pane, answers with number keys, and can leave and come back. The chat stays clean.

## Ask

1. Look things up first. Only ask what the files, mails, notes and this chat cannot tell you.
2. Write the form as JSON in the scratch folder:

```json
{"title": "Monthly report", "intro": "Five questions, about two minutes.", "lang": "en",
 "questions": [
  {"id": "period", "ask": "Which month?", "type": "one", "options": ["November", {"label": "October", "hint": "Data is complete"}],
   "why": "November still misses two days of data.", "default": "October"},
  {"id": "why_nov", "ask": "What is November needed for?", "type": "long", "if": {"period": "November"}},
  {"id": "logo", "ask": "Do you have a new logo?", "type": "files"}]}
```

3. Run this with `run_in_background: true`, then say in one line that the form is open, and end the turn or go on with work that doesn't need the answers:

```sh
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/lokma.py" ask <form.json>
```

The command ends when the user presses Send. That wakes you up, and the output holds the answers. Carry on from there without asking again.

## Question fields

- `type`: `one`, `many`, `yesno`, `text` (one line), `long`, `number`, `date`, `scale` (`min`, `max`, `low`, `high`), `rank`, `files` (drop, paste or choose; the answer is the path).
- `ask`: the question, short enough to read at a glance. `why`: one sentence on what the answer changes. `context`: a draft or excerpt to judge, shown in a box.
- `default`: what you will do without an answer. Give one wherever you can. It lets the user skip.
- `options`: 2-6, your recommendation first. A note field is always there, so no "Other" is needed.
- `section`: a small label. `if`: ask only when an earlier answer matches.
- `lang` is needed: the language the user writes in, such as `en`, `tr`, `de` or `pt-BR`. The whole form is in that language, whatever language the task or its files are in: title, intro, questions, options, defaults and buttons.
- The buttons are there in English and Turkish. For any other language run `lokma.py check <form.json>` before `ask`. The first time it prints the button texts: translate them and add them to the form as `labels`. They are kept for the next form.

## Rules

- At most 9 questions, better 5. Most important first, because the user may stop halfway.
- One matter per question. Never put two questions in one.
- "YOU CHOOSE" in the answers means: decide, and say in one line what you chose. "no answer" means the default holds.
- Never ask for passwords, keys or tokens in a form: the answers are saved as plain text on this Mac.
- After Send, sum up what you understood in one or two lines and start. Don't repeat the whole list.

## If something goes wrong

- Every change is saved at once in `~/.local/state/cmux-screen/forms/<id>/`. `lokma.py list` shows forms, `lokma.py answers <id>` prints a draft.
- Pane or chat closed: `lokma.py ask <id>` opens the same form with the answers in it.
- Not in cmux: the command prints an address that works in any browser on this Mac.
