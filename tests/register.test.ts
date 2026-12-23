import { expect, mock, test } from 'claude-code/testing'

const FORK = {
  command: 'fork',
  args: 'which word?',
  origin: { kind: 'composer' },
  presentation: { isFullscreen: false, columns: 120 },
} as const
const IN_CMUX = { CMUX_WORKSPACE_ID: 'w', HOME: '/home/me' }

test('/fork gets a pane, and its answer stays as it was', async ($, on) => {
  const ran: string[][] = []
  mock.env(on, IN_CMUX)
  on('session.id', () => ({ value: 'parent-id' }))
  on('command.run', () => ({ text: 'session running' }))
  on('process.run', (_, e) => {
    ran.push([...e.argv].slice(-2))
    return { value: { exitCode: 0, stdout: 'opened', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })

  const answer = await $.command.run(FORK)

  expect(answer.text).toBe('session running')
  expect(ran).toEqual([['fork', 'parent-id']])
})

test('outside cmux /fork is left alone', async ($, on) => {
  let ran = 0
  mock.env(on, { HOME: '/home/me' })
  on('command.run', () => ({ text: 'session running' }))
  on('process.run', () => {
    ran++
    return { deny: 'no' }
  })

  await $.command.run(FORK)

  expect(ran).toBe(0)
})

test('a pane that fails does not take /fork down, and /fork runs once', async ($, on) => {
  let forks = 0
  mock.env(on, IN_CMUX)
  on('session.id', () => ({ value: 'parent-id' }))
  on('command.run', () => {
    forks++
    return { text: 'session running' }
  })
  on('process.run', () => {
    throw new Error('no python3')
  })

  const answer = await $.command.run(FORK)

  expect(answer.text).toBe('session running')
  expect(forks).toBe(1)
})
