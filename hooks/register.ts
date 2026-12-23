import type { EngineInterface, Register } from 'claude-code'

const SHOW = 'mcp__cmux-screen__show'
const OPEN = 'mcp__cmux-screen__open_session'
const BY_HAND = 'Look at the screen before you try again: `stage.py list` in the cmux-screen skill shows what is there.'

let copies: string[] = [] // prompts for forks that Claude asked for in this turn

async function script($: EngineInterface, name: string, args: string[], stdin = '') {
  const ran = await $.process.run(['/usr/bin/env', 'python3', `${$.plugin.root}/scripts/${name}`, ...args], { stdin })
  const said = (ran.stdout + ran.stderr).trim()

  return ran.exitCode === 0 ? { text: said } : { error: said || `${name} failed` }
}

/** Gives the fork that this chat has just made a pane. The fork runs on without one, so a failure is only told. */
async function showFork($: EngineInterface) {
  const pane = await script($, 'session.py', ['fork', await $.session.id()])
  if (pane.error !== undefined) $.ui.toast(`The fork runs, but it has no pane: ${pane.error}`)
}

/** A fork starts with its parent's screen identity. session.py notes the pane it really got. */
async function adoptPane($: EngineInterface) {
  if ((await $.env.get('CLAUDE_CODE_SESSION_KIND')) !== 'bg') return true
  const state = (await $.env.get('CMUXSCREEN_STATE')) || `${await $.env.get('HOME')}/.local/state/cmux-screen`
  const file = `${state}/stage/forks/${(await $.session.id()).slice(0, 8)}.json`
  try {
    const { surface, workspace } = JSON.parse(await $.fs.read(file))
    await $.env.set('CMUX_SURFACE_ID', surface)
    await $.env.set('CMUX_PANEL_ID', surface)
    await $.env.set('CMUX_WORKSPACE_ID', workspace)

    return true
  } catch {
    return false // no pane yet
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    if (!e.isInteractive || !(await $.env.get('CMUX_WORKSPACE_ID'))) return next(e)

    await $.tool.register({
      name: 'show',
      title: 'Show beside the chat',
      description:
        'Show files or pages in the side pane next to this chat in cmux. The user keeps the keyboard focus. When the user says "show me", "open" or "let me see" about a file or page, they mean this, not its text in the chat. The user also wants you to decide this yourself, without being asked: show what you just made, and the file or page your answer is about when they have to read, check, send or choose something in it. Open it before you write the answer. Leave the pane alone for small edits and for files you only read for yourself. Takes absolute paths (Markdown, HTML, PDF, images, Excel, code) and https links, claude.ai artifacts included. The last target stays in front. For moving panes, progress, reminders and the page with all sessions, load the cmux-screen skill.',
      inputSchema: {
        type: 'object',
        required: ['targets'],
        properties: {
          targets: { type: 'array', minItems: 1, items: { type: 'string' } },
          only: { type: 'boolean', description: 'Also close what this chat showed before. For a new step or subject.' },
          width: { type: 'integer', minimum: 20, maximum: 80, description: 'Width of the side pane in percent: 60 to read, 50 to type.' },
        },
      },
      isDeferred: false,
    })
    await $.tool.register({
      name: 'open_session',
      title: 'Open a chat in a new pane',
      description:
        'Start another Claude chat in its own cmux pane next to this one. Use it when the user asks for a new session, thread or chat, or to fork this one. A fresh chat knows nothing about this conversation, so the prompt must hold what it needs: the goal, file paths, decisions and limits. With copy the new chat has this whole conversation. The user carries on there; for work whose result you need here, use a subagent instead.',
      inputSchema: {
        type: 'object',
        required: ['title', 'prompt'],
        properties: {
          title: { type: 'string', description: 'Short name for the tab. A copy gets its name from the prompt.' },
          prompt: { type: 'string', description: 'The first message of the new chat.' },
          copy: { type: 'boolean', description: 'Fork this conversation instead of starting fresh.' },
          cwd: { type: 'string', description: 'Folder to start in, absolute. Default: the folder of this chat. Not for a copy.' },
        },
      },
      isDeferred: false,
    })

    let tries = 0
    const timer = $.clock.every(1000, async () => {
      if ((await adoptPane($)) || ++tries >= 20) timer.cancel()
    })

    return next(e)
  })

  // subagents leave the screen alone
  on('tool.offer', { tool: [SHOW, OPEN] }, ($, e, next) => (e.agentId ? { isOffered: false } : next(e))).catch(($, e, next) =>
    next.called ? next(e) : { isOffered: false },
  )

  on('tool.run', { tool: SHOW }, async ($, e) => {
    const { targets, only, width } = e as unknown as { targets: string[]; only?: boolean; width?: number }
    const shown = await script($, 'stage.py', [only ? 'only' : 'show', ...targets])
    if (shown.error !== undefined) return { deny: shown.error }
    const sized = width ? await script($, 'stage.py', ['width', String(width)]) : undefined

    return { result: [shown.text, sized?.text ?? sized?.error].filter(Boolean).join('\n') }
  }).catch(() => ({ deny: `The side pane did not answer. ${BY_HAND}` }))

  on('tool.run', { tool: OPEN }, async ($, e) => {
    const { title, prompt, copy, cwd } = e as unknown as { title: string; prompt: string; copy?: boolean; cwd?: string }
    if (copy) {
      copies.push(prompt) // a command cannot run inside a turn

      return { result: 'The copy opens in its own pane as soon as this turn ends.' }
    }
    const made = await script($, 'session.py', ['new', title, '--cwd', cwd ?? (await $.session.cwd()), '--prompt-file', '-'], prompt)

    return made.error !== undefined ? { deny: made.error } : { result: made.text }
  }).catch(() => ({ deny: `The new chat did not open. ${BY_HAND}` }))

  on('turn.complete', async ($, e, next) => {
    const ended = await next(e)
    if (!e.agentId && copies.length) {
      const prompts = copies
      copies = []
      $.clock.after(200, async () => {
        for (const args of prompts) {
          await $.command.run({ command: 'fork', args }) // the hook below does not hear the plugin's own call
          await showFork($)
        }
      })
    }

    return ended
  })

  // the person's own /fork
  on('command.run', { command: 'fork' }, async ($, e, next) => {
    const forked = await next(e)
    if (await $.env.get('CMUX_WORKSPACE_ID')) await showFork($)

    return forked
  }).catch(($, e, next) => next(e)) // a fork without a pane is still a fork: never refuse it, never run it twice
}
