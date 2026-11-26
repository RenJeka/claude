import { expect, mock, test } from 'claude-code/testing'

const PANE = {
  plugin: 'session-dash',
  component: 'Pane',
  requestId: 'session-dash',
  props: {
    title: 'Сесія',
    isFocused: false,
    bodyColumns: 80,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const TABS = ['overview', 'skills', 'mcp', 'agents', 'plugins', 'context', 'timeline'] as const

test('every tab draws, on every surface, after a tool call', async ($, on) => {
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('tool.call', () => ({ result: {} }))
  on('settings.read', () => ({
    value: { hooks: { PreToolUse: [{ matcher: 'Bash', hooks: [{ type: 'command', command: 'x' }] }] } },
  }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  await $.tool.call({ tool: 'mcp__wmux__pane_list' })
  await clock.advance(100)

  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /оновлено/ }))?.text).toMatch(/оновлено/)

    for (const tab of TABS) {
      await ui.press({ key: `tab-${tab}` })
    }
    await ui.press({ key: 'tab-overview' })
    expect((await ui.find({ type: 'Text', text: /Найчастіші інструменти/ }))?.text).toMatch(/Найчастіші інструменти/)
    expect((await ui.find({ type: 'Text', text: /Bash/ }))?.text).toMatch(/Bash/)

    await ui.press({ key: 'tab-mcp' })
    expect((await ui.find({ type: 'Text', text: /^wmux$/ }))?.text).toMatch(/^wmux$/)

    await ui.press({ key: 'tab-plugins' })
    expect((await ui.find({ type: 'Text', text: /PreToolUse/ }))?.text).toMatch(/PreToolUse/)

    await ui.press({ key: 'tab-timeline' })
    expect((await ui.find({ type: 'Text', text: /Журнал запитів/ }))?.text).toMatch(/Журнал запитів/)
    await ui.unmount()
  }
})

test('the journal shows each request with its tools, the waterfall the last one', async ($, on) => {
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('tool.call', () => ({ result: {} }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('turn.complete', (_, e) => ({ text: e.answer }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await clock.advance(1000)
  await $.prompt.submit({ text: 'Перевір логи', wait: false, origin: { kind: 'composer' } })
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  await $.tool.call({ tool: 'Bash', command: 'pwd' })
  await $.tool.call({ tool: 'Read', file_path: '/a' })
  await clock.advance(2000)
  await $.turn.complete({ answer: 'Готово', durationMs: 2000, isAborted: false, turnId: 't1', reason: 'answer' })
  await clock.advance(100)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'tab-timeline' })
  expect((await ui.find({ type: 'Text', text: /Перевір логи/ }))?.text).toMatch(/Перевір логи/)
  expect((await ui.find({ type: 'Text', text: /Bash ×2 · Read/ }))?.text).toMatch(/Bash ×2 · Read/)
  expect((await ui.find({ type: 'Text', text: /кеш ще 60 хв/ }))?.text).toMatch(/кеш ще 60 хв/)

  await ui.press({ key: 'tlv-last' })
  expect((await ui.find({ type: 'Text', text: /^Read$/ }))?.text).toBe('Read')
  await ui.unmount()
})

test('the button above the prompt opens the pane', async ($, on) => {
  mock.clock(on)
  const opened: string[] = []
  on('ui.panes', () => ({ value: [] }))
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })

  const ui = await $.ui.mount({
    plugin: 'session-dash',
    component: 'AbovePrompt',
    surface: 'desktop',
    props: {
      hasSurvey: false,
      isCollapsed: false,
      isWorking: false,
      maxRows: 10,
      bodyColumns: 80,
      scroll: { offset: 0, bodyRows: 10 },
      view: {},
    },
  })
  expect((await ui.find({ type: 'Text', text: /інструментів 0/ }))?.text).toMatch(/інструментів 0/)
  await ui.press({ key: 'dash-toggle' })
  expect(opened).toEqual(['session-dash'])
  await ui.unmount()
})

test('the desktop app attaching to a terminal session opens the pane', async ($, on) => {
  const clock = mock.clock(on)
  const opened: string[] = []
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('session.attach', (_, e) => ({ clientId: e.clientId }))

  await $.session.attach({ surface: 'desktop', clientId: 'desktop:default' })
  await clock.advance(50)
  expect(opened).toEqual(['session-dash'])
})

test('a value an earlier version stored is declined', async ($, on) => {
  mock.clock(on)
  on('state.get', () => ({ value: { value: [{ bogus: true }], version: 1 } }))

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /оновлено/ }))?.text).toMatch(/оновлено/)
  await ui.unmount()
})

test('a request after an hour of quiet is marked as a cache reset', async ($, on) => {
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('turn.complete', (_, e) => ({ text: e.answer }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: 'перший', wait: false, origin: { kind: 'composer' } })
  await clock.advance(1000)
  await $.turn.complete({ answer: 'так', durationMs: 1000, isAborted: false, turnId: 't1', reason: 'answer' })
  await clock.advance(61 * 60 * 1000)
  await $.prompt.submit({ text: 'другий', wait: false, origin: { kind: 'composer' } })
  await clock.advance(100)

  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'tab-timeline' })
  expect((await ui.find({ type: 'Text', text: /кеш скинуто: пауза/ }))?.text).toMatch(/пауза 1 год 1 хв/)
  expect((await ui.find({ type: 'Text', text: /^кеш скинуто$|· кеш скинуто/ }))?.text).toMatch(/кеш скинуто/)
  await ui.unmount()
})

test('a pasted block reads as 📋 and a skill is named once', async ($, on) => {
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('tool.call', () => ({ result: {} }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: '<pasted_content id="7">ls -la</pasted_content>', wait: false, origin: { kind: 'composer' } })
  await $.tool.call({ tool: 'Skill', skill: 'session-start' })
  await $.skill.prompt({ skill: 'session-start', text: 'інструкції скіла' })
  await clock.advance(100)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'tab-timeline' })
  expect((await ui.find({ type: 'Text', text: /📋/ }))?.text).toBe('📋 ls -la')
  expect((await ui.find({ type: 'Text', text: /скіл session-start/ }))?.text).toBe('скіл session-start')
  await ui.unmount()
})
