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
    // One overview for every surface: the same cards, the same legend.
    expect((await ui.find({ type: 'Text', text: /^Запас сесії$/ }))?.text).toBe('Запас сесії')
    expect((await ui.find({ type: 'Text', text: /^Bash $/ }))?.text).toBe('Bash ')
    // The folder line stays as the last surface left it: each press flips it.
    const before = (await ui.find({ key: 'about-toggle' }))?.text
    await ui.press({ key: 'about-toggle' })
    expect((await ui.find({ key: 'about-toggle' }))?.text).toBe(before === 'показати теку' ? 'сховати теку' : 'показати теку')
    if (surface === 'terminal') {
      // The terminal draws the strips in characters.
      expect((await ui.find({ type: 'Text', text: /^█+$/ }))?.text).toMatch(/█/)
    }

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

test('a pane the app does not place says why, once', async ($, on) => {
  const clock = mock.clock(on)
  const toasts: string[] = []
  on('ui.open', () => ({ value: { isPlaced: false, reason: 'unasked below 144 columns: 96 now' } }))
  on('ui.toast', (_, e) => {
    toasts.push(String((e as { text?: unknown }).text ?? e))
    return { value: undefined }
  })
  on('session.attach', (_, e) => ({ clientId: e.clientId }))

  await $.session.attach({ surface: 'desktop', clientId: 'desktop:default' })
  await clock.advance(50)
  expect(toasts.length).toBe(1)
  expect(toasts[0]).toMatch(/96 now.*\/dash/)
})

test('in the app the hint line and each reply carry the 📊 button; the terminal does not', async ($, on) => {
  mock.clock(on)
  const opened: string[] = []
  on('ui.panes', () => ({ value: [] }))
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })

  const reply = { text: 'Готово', isFirstOfReply: true }
  const app = await $.ui.mount({ plugin: 'session-dash', component: 'AssistantMessage', surface: 'desktop', props: reply })
  expect((await app.find({ type: 'Text', text: /engine/ }))?.text).toBe('engine')
  await app.press({ key: 'dash-reply' })
  expect(opened).toEqual(['session-dash'])
  await app.unmount()

  const hint = await $.ui.mount({
    plugin: 'session-dash',
    component: 'PromptHint',
    surface: 'desktop',
    props: { isDraft: false, isWorking: false, hint: '? for shortcuts' },
  })
  await hint.press({ key: 'dash-hint' })
  expect(opened).toEqual(['session-dash', 'session-dash'])
  await hint.unmount()

  const term = await $.ui.mount({ plugin: 'session-dash', component: 'AssistantMessage', surface: 'terminal', props: reply })
  expect(await term.find({ type: 'Button' })).toBeUndefined()
  await term.unmount()
})

test('/dash текст answers in text; /dash where no pane is placed falls back to it', async ($, on) => {
  const clock = mock.clock(on)
  let placed = true
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: placed ? { isPlaced: true } : { isPlaced: false, reason: 'no-surface: nothing draws' } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('tool.call', () => ({ result: {} }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('turn.complete', (_, e) => ({ text: e.answer }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.prompt.submit({ text: 'Перевір логи', wait: false, origin: { kind: 'composer' } })
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  await $.tool.call({ tool: 'Bash', command: 'pwd' })
  await clock.advance(2000)
  await $.turn.complete({ answer: 'Готово', durationMs: 2000, isAborted: false, turnId: 't1', reason: 'answer' })
  await clock.advance(100)

  const presentation = { isFullscreen: false, columns: 80 }
  const run = (args: string, kind: 'composer' | 'bridge' = 'composer') =>
    $.command.run({ command: 'dash', args, origin: { kind }, presentation })

  const asText = await run('текст')
  expect(asText.text).toMatch(/📊 Сесія/)
  expect(asText.text).toMatch(/кеш ще 60 хв/)
  expect(asText.text).toMatch(/найчастіші: Bash ×2/)
  expect(asText.text).toMatch(/- \d\d:\d\d · 2 с · Перевір логи — Bash ×2/)

  expect((await run('')).text).toBe('Дашборд сесії відкрито.')
  expect((await run('', 'bridge')).text).toMatch(/📊 Сесія/)

  placed = false
  const fallback = await run('')
  expect(fallback.text).toMatch(/Панель тут не відкрилась \(no-surface/)
  expect(fallback.text).toMatch(/Останні запити/)
})

test('the first prompt, the session name and a forked skill as an agent', async ($, on) => {
  const clock = mock.clock(on)
  const transcript = [
    '{"type":"user","message":"x"}',
    '{"type":"custom-title","customTitle":"Стара назва","sessionId":"s"}',
    '{"type":"custom-title","customTitle":"Імпорт карток","sessionId":"s"}',
  ].join('\n')
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.info', () => ({ value: { transcriptPath: '/t.jsonl' } as never }))
  on('fs.stat', () => ({ value: { size: transcript.length } as never }))
  on('fs.read', () => ({ value: transcript }))
  on('session.messages', () => ({
    value: [
      { role: 'user', text: 'Caveat: the messages below', toolUses: [] },
      { role: 'user', text: 'Зроби імпорт колонок N–AJ', toolUses: [] },
      { role: 'user', text: 'друге', toolUses: [] },
    ] as never,
  }))
  on('agent.list', () => ({ value: [{ id: 'a1', type: 'fork', description: 'code-review', status: 'running' }] as never }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.prompt.submit({ text: 'третє', wait: false, origin: { kind: 'composer' } })
  await clock.advance(16_000)

  for (const surface of ['desktop', 'terminal'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /^Імпорт карток$/ }))?.text).toBe('Імпорт карток')
    await ui.press({ key: 'tab-timeline' })
    await ui.press({ key: 'tlv-first' })
    expect((await ui.find({ type: 'Text', text: /Зроби імпорт/ }))?.text).toBe('Зроби імпорт колонок N–AJ')
    await ui.press({ key: 'tab-agents' })
    expect((await ui.find({ type: 'Text', text: /^code-review$/ }))?.text).toBe('code-review')
    await ui.press({ key: 'tab-overview' })
    await ui.unmount()
  }
})

test('an agent run opens to its prompt, its answer and who it is', async ($, on) => {
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'dash' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.scroll', () => ({}))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.messages', () => ({ value: [] }))
  on('agent.list', () => ({ value: [] }))
  on('agent.spawn', () => ({ model: 'claude-haiku-5-5', agentId: 'ag7' }))
  on('turn.complete', (_, e) => ({ text: e.answer }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.agent.spawn({
    tool_use_id: 'tu7',
    prompt: 'Знайди тести\nі перелічи їх',
    description: 'пошук тестів',
    subagentType: 'Explore',
    provider: { plugin: 'engine', tier: 'core' },
  } as never)
  await clock.advance(5000)
  await $.turn.complete({ agentId: 'ag7', answer: 'Знайшов 3 файли', durationMs: 5000, isAborted: false, turnId: 'tA', reason: 'answer' })
  await clock.advance(100)

  for (const surface of ['desktop', 'terminal'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    await ui.press({ key: 'tab-agents' })
    expect((await ui.find({ type: 'Text', text: /^пошук тестів$/ }))?.text).toBe('пошук тестів')
    await ui.press({ key: 'agent-ag7' })
    expect((await ui.find({ type: 'Text', text: /Знайди тести/ }))?.text).toBe('Знайди тести\nі перелічи їх')
    expect((await ui.find({ type: 'Text', text: /^Знайшов 3 файли$/ }))?.text).toBe('Знайшов 3 файли')
    expect((await ui.find({ type: 'Text', text: /^claude-haiku-5-5$/ }))?.text).toBe('claude-haiku-5-5')
    await ui.press({ key: 'agent-ag7' })
    expect(await ui.find({ type: 'Text', text: /^Знайшов 3 файли$/ })).toBeUndefined()
    await ui.unmount()
  }
})
