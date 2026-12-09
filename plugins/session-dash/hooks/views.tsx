import type { Elements, RenderElement } from 'claude-code'

import type { DashAgentRun, DashEvent, DashSnap, DashStats } from '../types'
import {
  KIND_THEME,
  PALETTE,
  clip,
  fmtAgo,
  fmtClock,
  fmtMs,
  fmtTok,
  fmtUsd,
  keyOf,
  mcpServerOf,
  mcpToolOf,
  pct,
  plural,
  sourceLabel,
  xml,
} from './format'

export type UI = Pick<Elements['terminal'], 'Box' | 'Text' | 'Button'> & {
  Svg?: Elements['desktop']['Svg']
}

export type Data = {
  snap: DashSnap | null
  stats: DashStats
  events: DashEvent[]
  now: number
  cols: number
  skillSource: string
  timelineView: string
  aboutOpen: boolean
  /** The agent run whose details are open, or ''. */
  agentOpen: string
  /** Where the pane is drawn: `terminal`, `desktop`, `vscode` or `mobile`. */
  surface: string
}

export type Acts = {
  setTab: (tab: string) => void
  setSkillSource: (source: string) => void
  setTimelineView: (view: string) => void
  toggleAbout: () => void
  toggleAgent: (id: string) => void
  refresh: () => void
}

export const TABS: { id: string; label: string; hotkey: string }[] = [
  { id: 'overview', label: '📊 Огляд', hotkey: '1' },
  { id: 'skills', label: '🧩 Скіли', hotkey: '2' },
  { id: 'mcp', label: '🔌 MCP', hotkey: '3' },
  { id: 'agents', label: '🤖 Агенти', hotkey: '4' },
  { id: 'plugins', label: '📦 Плагіни', hotkey: '5' },
  { id: 'context', label: '🧠 Контекст', hotkey: '6' },
  { id: 'timeline', label: '🕒 Таймлайн', hotkey: '7' },
]

const ctxColor = (p: number | undefined) =>
  p === undefined ? 'inactive' : p >= 85 ? 'error' : p >= 60 ? 'warning' : 'success'

const statusIcon = (s: string) =>
  s === 'completed' ? '✓' : s === 'failed' || s === 'killed' ? '✗' : s === 'running' ? '▶' : '…'

const statusColor = (s: string) =>
  s === 'completed' ? 'success' : s === 'failed' || s === 'killed' ? 'error' : s === 'running' ? 'claude' : 'inactive'

// ── Shared pieces ───────────────────────────────────────────────────────────
// Nothing here changes on hover: every row keeps its size, so nothing moves.

const Section = (ui: UI, title: string, hint: string | undefined, body: RenderElement | RenderElement[]) => {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column" marginTop={1}>
      <Box flexDirection="row" gap={1}>
        <Text weight="semibold">{title}</Text>
        {hint !== undefined && (
          <Text dimColor size="footnote">
            {hint}
          </Text>
        )}
      </Box>
      {body}
    </Box>
  )
}

/** A thin bar: the filled part in `color`, the rest dim. */
const Meter = (ui: UI, percent: number, width: number, color = 'claude') => {
  const { Text } = ui
  const filled = Math.max(0, Math.min(width, Math.round((percent / 100) * width)))
  return (
    <Text mono>
      <Text color={color}>{'━'.repeat(filled)}</Text>
      <Text dimColor>{'─'.repeat(width - filled)}</Text>
    </Text>
  )
}

/** A figure with a small label above and a small note under it. */
const Stat = (ui: UI, key: string, label: string, value: string, note: string, color = 'text') => {
  const { Box, Text } = ui
  return (
    <Box key={key} flexDirection="column" minWidth={15} paddingRight={2}>
      <Text dimColor size="caption">
        {label}
      </Text>
      <Text weight="semibold" color={color} tabular>
        {value}
      </Text>
      <Text dimColor size="footnote" wrap="truncate-end">
        {note}
      </Text>
    </Box>
  )
}

const Dim = (ui: UI, text: string) => {
  const { Text } = ui
  return (
    <Text dimColor size="footnote">
      {text}
    </Text>
  )
}

// ── Header and tab bar ──────────────────────────────────────────────────────

export const Header = (ui: UI, d: Data, tab: string, isRefreshing: boolean, acts: Acts) => {
  const { Box, Text, Button } = ui
  const s = d.snap
  const up = s ? d.now - s.startedAt : undefined
  const cache = cacheText(d.events, d.now)
  return (
    <Box flexDirection="column">
      <Box flexDirection="row" gap={1} flexWrap="wrap">
        <Text weight="semibold">{s?.model ?? '—'}</Text>
        <Text dimColor size="footnote">
          {s ? `з ${fmtClock(s.startedAt, d.now)}, ` : ''}
          {fmtMs(up)} · {fmtUsd(s?.costUsd)} ·{' '}
        </Text>
        <Text color={ctxColor(s?.ctx.percent)} size="footnote">
          контекст {s?.ctx.percent ?? '—'}%
        </Text>
        {cache !== undefined && (
          <Text color={cache === 'кеш скинуто' ? 'warning' : 'success'} size="footnote">
            · {cache}
          </Text>
        )}
        <Text dimColor size="footnote">
          · оновлено {s ? fmtAgo(s.at, d.now) : 'ще ні'}
        </Text>
      </Box>
      <Box flexDirection="row" gap={1} flexWrap="wrap" marginTop={1}>
        {TABS.map(t => (
          <Button
            key={`tab-${t.id}`}
            label={t.label}
            hotkey={t.hotkey}
            variant={t.id === tab ? 'primary' : 'secondary'}
            onPress={() => acts.setTab(t.id)}
          />
        ))}
        <Button key="refresh" label={isRefreshing ? '…' : '↻'} hotkey="r" onPress={() => acts.refresh()} />
      </Box>
    </Box>
  )
}

// ── Overview ────────────────────────────────────────────────────────────────

// One list of cards, drawn by both surfaces: see «Overview» at the end of the file.

// ── Skills ──────────────────────────────────────────────────────────────────

export const Skills = (ui: UI, d: Data, acts: Acts) => {
  const { Box, Text, Button } = ui
  const s = d.snap
  const st = d.stats
  const all = s?.skills ?? []
  const used = Object.entries(st.skills).sort((a, b) => b[1].last - a[1].last || b[1].n - a[1].n)
  const sources = new Map<string, number>()
  for (const k of all) sources.set(k.source, (sources.get(k.source) ?? 0) + 1)
  const shown = all
    .filter(k => d.skillSource === 'all' || k.source === d.skillSource)
    .sort((a, b) => Number(b.name in st.skills) - Number(a.name in st.skills) || a.name.localeCompare(b.name))
  const listTokens = all.reduce((n, k) => n + k.tokens, 0)

  return (
    <Box flexDirection="column">
      <Box flexDirection="row" flexWrap="wrap" marginTop={1}>
        {Stat(ui, 'sk-total', 'Доступно', String(s?.skillsTotal ?? '—'), `для моделі ${s?.skillsIncluded ?? '—'}`)}
        {Stat(ui, 'sk-tok', 'Займають', `~${fmtTok(listTokens)}`, 'токенів')}
        {Stat(ui, 'sk-used', 'Використано', String(used.length), 'у цій сесії', 'merged')}
      </Box>

      {Section(ui, 'Використані', used.length === 0 ? 'поки жодного' : undefined, used.map(([name, u], i) => (
        <Box key={keyOf('used', name, i)} flexDirection="row" gap={1}>
          <Text color="merged">●</Text>
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="truncate-end">{name}</Text>
          </Box>
          <Text dimColor size="footnote">
            {u.pluginName ?? sourceLabel(u.source)}
          </Text>
          <Text tabular>{u.n}×</Text>
          <Box width={12} justifyContent="flex-end">
            <Text dimColor size="footnote">
              {u.last > 0 ? fmtAgo(u.last, d.now) : 'раніше'}
            </Text>
          </Box>
        </Box>
      )))}

      {Section(ui, 'Усі скіли', undefined, (
        <Box flexDirection="column">
          <Box flexDirection="row" gap={1} flexWrap="wrap">
            <Button
              key="src-all"
              label={`усі ${all.length}`}
              variant={d.skillSource === 'all' ? 'primary' : 'secondary'}
              onPress={() => acts.setSkillSource('all')}
            />
            {[...sources.entries()].map(([src, n]) => (
              <Button
                key={`src-${src}`}
                label={`${sourceLabel(src)} ${n}`}
                variant={d.skillSource === src ? 'primary' : 'secondary'}
                onPress={() => acts.setSkillSource(src)}
              />
            ))}
          </Box>
          {shown.length === 0 && Dim(ui, 'Немає даних — натисніть ↻.')}
          {shown.map((k, i) => (
            <Box key={keyOf('sk', k.name, i)} flexDirection="row" gap={1}>
              <Text color={k.name in st.skills ? 'merged' : 'inactive'}>{k.name in st.skills ? '●' : '○'}</Text>
              <Box flexGrow={1} flexShrink={1}>
                <Text wrap="truncate-end">{k.name}</Text>
              </Box>
              <Text dimColor size="footnote">
                {k.pluginName ?? sourceLabel(k.source)}
              </Text>
              <Box width={6} justifyContent="flex-end">
                <Text dimColor size="footnote" tabular>
                  {fmtTok(k.tokens)}
                </Text>
              </Box>
            </Box>
          ))}
        </Box>
      ))}
    </Box>
  )
}

// ── MCP ─────────────────────────────────────────────────────────────────────

export const Mcp = (ui: UI, d: Data) => {
  const { Box, Text } = ui
  const s = d.snap
  const st = d.stats
  type Server = { tools: string[]; loaded: number; tokens: number }
  const servers = new Map<string, Server>()
  const get = (name: string) => {
    const has = servers.get(name)
    if (has) return has
    const made: Server = { tools: [], loaded: 0, tokens: 0 }
    servers.set(name, made)
    return made
  }
  for (const t of s?.mcpTools ?? []) {
    const one = get(t.server)
    one.tools.push(mcpToolOf(t.name))
    one.tokens += t.tokens
    if (t.isLoaded) one.loaded += 1
  }
  if ((s?.mcpTools ?? []).length === 0) {
    for (const t of s?.tools ?? []) if (t.mcp) get(mcpServerOf(t.name) ?? t.name).tools.push(mcpToolOf(t.name))
  }
  for (const name of Object.keys(st.mcp)) get(name)
  const rows = [...servers.entries()].sort(
    (a, b) => (st.mcp[b[0]]?.n ?? 0) - (st.mcp[a[0]]?.n ?? 0) || a[0].localeCompare(b[0]),
  )
  const recent = d.events.filter(e => e.kind === 'mcp').slice(-10).reverse()

  return (
    <Box flexDirection="column">
      {Section(ui, 'Сервери', String(rows.length), [
        <Box key="mcp-head" flexDirection="row" gap={1}>
          <Box flexGrow={1}>
            <Text dimColor size="caption">
              сервер
            </Text>
          </Box>
          <Box width={9} justifyContent="flex-end">
            <Text dimColor size="caption">
              інструменти
            </Text>
          </Box>
          <Box width={7} justifyContent="flex-end">
            <Text dimColor size="caption">
              токени
            </Text>
          </Box>
          <Box width={7} justifyContent="flex-end">
            <Text dimColor size="caption">
              виклики
            </Text>
          </Box>
        </Box>,
        ...rows.map(([name, srv], i) => {
          const c = st.mcp[name]
          return (
            <Box key={keyOf('mcp', name, i)} flexDirection="row" gap={1}>
              <Text color={c && c.n > 0 ? 'ide' : 'inactive'}>{c && c.n > 0 ? '●' : '○'}</Text>
              <Box flexGrow={1} flexShrink={1}>
                <Text wrap="truncate-end">{name}</Text>
              </Box>
              <Box width={9} justifyContent="flex-end">
                <Text tabular>
                  {srv.loaded > 0 ? `${srv.loaded}/` : ''}
                  {srv.tools.length}
                </Text>
              </Box>
              <Box width={7} justifyContent="flex-end">
                <Text dimColor size="footnote" tabular>
                  {srv.tokens > 0 ? fmtTok(srv.tokens) : '—'}
                </Text>
              </Box>
              <Box width={7} justifyContent="flex-end">
                <Text tabular color={c && c.errors > 0 ? 'warning' : 'text'}>
                  {c?.n ?? 0}
                  {c && c.errors > 0 ? ` ✗${c.errors}` : ''}
                </Text>
              </Box>
            </Box>
          )
        }),
      ])}
      {Dim(ui, 'інструменти: завантажено / усього; решта підвантажується на вимогу')}

      {Section(ui, 'Останні виклики', recent.length === 0 ? 'ще не було' : undefined, recent.map((e, i) => (
        <Box key={keyOf('mcpc', e.id, i)} flexDirection="row" gap={1}>
          <Text color={e.isError ? 'error' : 'success'}>{e.isError ? '✗' : '✓'}</Text>
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="truncate-end">{e.label}</Text>
          </Box>
          <Text dimColor size="footnote">
            {fmtMs(e.ms)} · {fmtAgo(e.at, d.now)}
          </Text>
        </Box>
      )))}
    </Box>
  )
}

// ── Agents ──────────────────────────────────────────────────────────────────

const STATUS_UK: Record<string, string> = {
  running: 'працює',
  completed: 'завершено',
  failed: 'помилка',
  killed: 'зупинено',
  idle: 'чекає',
  pending: 'в черзі',
}

/** One run opened: who it is, then what it was asked and what it answered. */
const AgentDetails = (ui: UI, d: Data, a: DashAgentRun, status: string) => {
  const { Box, Text } = ui
  const app = isApp(ui, d)
  const meta: [string, string | undefined][] = [
    ['Тип', a.type],
    ['Назва', a.name],
    ['Модель', a.model],
    ['Джерело', a.provider === undefined ? undefined : a.provider === 'engine' ? 'вбудований' : a.provider],
    ['Статус', STATUS_UK[status] ?? status],
    ['Запущено', a.at > 0 ? fmtClock(a.at, d.now) : undefined],
    ['Тривалість', a.ms !== undefined ? fmtMs(a.ms) : undefined],
    ['Батько', a.parentId === undefined ? 'основна розмова' : `агент ${a.parentId.slice(0, 8)}`],
    ['ID', a.id],
  ]
  const block = (key: string, title: string, text: string | undefined, empty: string) => (
    <Box key={key} flexDirection="column">
      <Text weight="semibold" size="footnote">
        {title}
      </Text>
      {text === undefined || text === '' ? (
        Dim(ui, empty)
      ) : app ? (
        <Box paddingX="md" paddingY="sm" backgroundColor={BUBBLE.fill} borderStyle="round" borderColor={BUBBLE.fill}>
          <Text wrap="wrap" size="footnote">
            {text.length > FIRST_SHOWN ? `${text.slice(0, FIRST_SHOWN - 1)}…` : text}
          </Text>
        </Box>
      ) : (
        <Text wrap="wrap" size="footnote">
          {text.length > FIRST_SHOWN ? `${text.slice(0, FIRST_SHOWN - 1)}…` : text}
        </Text>
      )}
    </Box>
  )
  return (
    <Box
      flexDirection="column"
      gap="md"
      marginLeft={2}
      marginTop={app ? 'sm' : 0}
      marginBottom="md"
      {...(app ? { paddingX: 'lg' as const, paddingY: 'md' as const, backgroundColor: CARD.fill, borderStyle: 'round' as const, borderColor: CARD.edge } : {})}
    >
      <Box flexDirection="column">
        {meta
          .filter((m): m is [string, string] => m[1] !== undefined && m[1] !== '')
          .map(([k, v]) => (
            <Box key={`am-${k}`} flexDirection="row" gap={1}>
              <Box width={11}>
                <Text dimColor size="footnote">
                  {k}
                </Text>
              </Box>
              <Box flexShrink={1}>
                <Text size="footnote" wrap="truncate-end">
                  {v}
                </Text>
              </Box>
            </Box>
          ))}
      </Box>
      {block('ad-prompt', 'Вхідний промпт', a.prompt, 'не збережено: агент запущено до цієї версії мода або без виклику Agent (фоновий скіл)')}
      {block('ad-report', 'Відповідь', a.report, status === 'running' ? 'ще працює' : 'не збережено')}
    </Box>
  )
}

export const Agents = (ui: UI, d: Data, acts: Acts) => {
  const { Box, Text, Button } = ui
  const s = d.snap
  const st = d.stats
  const live = new Map((s?.liveAgents ?? []).map(a => [a.id, a]))
  const runs = [...st.agents].reverse()
  const byType = new Map<string, number>()
  for (const a of st.agents) byType.set(a.type, (byType.get(a.type) ?? 0) + 1)

  return (
    <Box flexDirection="column">
      {byType.size > 0 && (
        <Box flexDirection="row" gap={2} marginTop={1} flexWrap="wrap">
          {[...byType.entries()].map(([t, n]) => (
            <Text key={`bt-${t}`}>
              <Text color="warning">{t}</Text>
              <Text dimColor size="footnote">
                {' '}
                ×{n}
              </Text>
            </Text>
          ))}
        </Box>
      )}
      {Section(ui, 'Запуски', runs.length === 0 ? 'поки жодного' : 'натисніть рядок, щоб побачити промпт і відповідь', runs.map((a, i) => {
        const status = live.get(a.id)?.status ?? a.status
        const open = d.agentOpen === a.id
        return (
          <Box key={keyOf('agr', a.id, i)} flexDirection="column">
            <Button key={`agent-${a.id}`} plain onPress={() => acts.toggleAgent(a.id)}>
              <Box flexDirection="row" gap={1}>
                <Text dimColor>{open ? '▾' : '▸'}</Text>
                <Text color={statusColor(status)}>{statusIcon(status)}</Text>
                <Box width={16}>
                  <Text color="warning" wrap="truncate-end">
                    {a.type}
                  </Text>
                </Box>
                <Box flexGrow={1} flexShrink={1}>
                  <Text wrap="truncate-end">{a.description || a.name || '—'}</Text>
                </Box>
                <Text dimColor size="footnote">
                  {a.ms !== undefined ? fmtMs(a.ms) : status === 'running' ? 'працює' : ''}
                </Text>
              </Box>
            </Button>
            {open && AgentDetails(ui, d, a, status)}
          </Box>
        )
      }))}

      {Section(ui, 'Власні типи агентів', String((s?.customAgents ?? []).length), (s?.customAgents ?? []).map((a, i) => (
        <Box key={keyOf('ca', a.agentType, i)} flexDirection="row" gap={1}>
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="truncate-end">{a.agentType}</Text>
          </Box>
          <Text dimColor size="footnote">
            {sourceLabel(a.source)}
          </Text>
          <Box width={6} justifyContent="flex-end">
            <Text dimColor size="footnote" tabular>
              {fmtTok(a.tokens)}
            </Text>
          </Box>
        </Box>
      )))}
    </Box>
  )
}

// ── Plugins, hooks, commands, memory ────────────────────────────────────────

export const Plugins = (ui: UI, d: Data) => {
  const { Box, Text } = ui
  const s = d.snap
  const commands = s?.commands ?? []
  const bySource = new Map<string, string[]>()
  for (const c of commands) bySource.set(c.source, [...(bySource.get(c.source) ?? []), c.name])
  const base = (name: string) => name.split('@')[0] ?? name

  return (
    <Box flexDirection="column">
      {Section(ui, 'Плагіни', `${(s?.plugins ?? []).filter(p => p.isEnabled).length} увімкнено`, (s?.plugins ?? []).map((p, i) => {
        const cmds = commands.filter(c => c.plugin !== undefined && base(p.name) === c.plugin).length
        const skills = (s?.skills ?? []).filter(k => k.pluginName !== undefined && base(p.name) === k.pluginName).length
        return (
          <Box key={keyOf('pl', p.name, i)} flexDirection="row" gap={1}>
            <Text color={p.isEnabled ? 'success' : 'inactive'}>{p.isEnabled ? '●' : '○'}</Text>
            <Box flexGrow={1} flexShrink={1}>
              <Text wrap="truncate-end" dimColor={!p.isEnabled}>
                {p.name}
              </Text>
            </Box>
            <Text dimColor size="footnote">
              {[skills > 0 ? `скілів ${skills}` : '', cmds > 0 ? `команд ${cmds}` : ''].filter(Boolean).join(' · ')}
            </Text>
          </Box>
        )
      }))}

      {Section(ui, 'Хуки з налаштувань', (s?.hooks ?? []).length === 0 ? 'не налаштовано' : undefined, (
        <Box flexDirection="row" gap={2} flexWrap="wrap">
          {(s?.hooks ?? []).map(hook => (
            <Text key={`hook-${hook.event}`}>
              <Text color="permission">{hook.event}</Text>
              <Text dimColor size="footnote">
                {' '}
                ×{hook.count}
              </Text>
            </Text>
          ))}
        </Box>
      ))}

      {Section(ui, 'Слеш-команди', String(commands.length), [...bySource.entries()].map(([src, names], i) => (
        <Box key={keyOf('cmd', src, i)} flexDirection="row" gap={1}>
          <Box width={12}>
            <Text>{sourceLabel(src)}</Text>
          </Box>
          {Meter(ui, pct(names.length, commands.length), Math.max(6, Math.min(20, d.cols - 26)))}
          <Text tabular>{names.length}</Text>
        </Box>
      )))}

      {Section(ui, 'Пам’ять та інструкції', 'CLAUDE.md, правила', (s?.memoryFiles ?? []).map((f, i) => (
        <Box key={keyOf('mem', f.path, i)} flexDirection="row" gap={1}>
          <Box width={9}>
            <Text color="remember" size="footnote">
              {f.type}
            </Text>
          </Box>
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="truncate-start" size="footnote">
              {f.path}
            </Text>
          </Box>
          <Box width={6} justifyContent="flex-end">
            <Text dimColor size="footnote" tabular>
              {fmtTok(f.tokens)}
            </Text>
          </Box>
        </Box>
      )))}

      {s !== null && s.problems.length > 0 &&
        Section(ui, 'Не вдалося прочитати', undefined, s.problems.map((p, i) => (
          <Text key={`pr-${i}`} dimColor size="footnote">
            {clip(p, 200)}
          </Text>
        )))}
    </Box>
  )
}

// ── Context ─────────────────────────────────────────────────────────────────

const contextSvg = (s: DashSnap) => {
  const W = 640
  const used = s.categories.filter(c => c.kind !== 'deferred')
  const total = Math.max(1, s.ctxMax || used.reduce((n, c) => n + c.tokens, 0))
  let x = 0
  const segs: string[] = []
  const legend: string[] = []
  used.forEach((c, i) => {
    const w = (c.tokens / total) * W
    const color = c.kind === 'free' ? '#9993' : c.kind === 'buffer' ? '#9997' : PALETTE[i % PALETTE.length]
    segs.push(`<rect x="${x.toFixed(1)}" y="0" width="${Math.max(0.5, w).toFixed(1)}" height="14" fill="${color}"/>`)
    const col = i % 3
    const row = Math.floor(i / 3)
    legend.push(
      `<g transform="translate(${col * 214},${26 + row * 18})"><rect width="9" height="9" rx="2" fill="${color}"/><text x="15" y="9" font-size="11" font-family="system-ui,sans-serif" fill="#8a8a8a">${xml(clip(c.name, 22))} · ${fmtTok(c.tokens)}</text></g>`,
    )
    x += w
  })
  if (s.autoCompactAt !== undefined) {
    const ax = (s.autoCompactAt / total) * W
    segs.push(`<line x1="${ax.toFixed(1)}" x2="${ax.toFixed(1)}" y1="-3" y2="17" stroke="#e06c75" stroke-width="1.5"/>`)
  }
  const height = 26 + Math.ceil(used.length / 3) * 18
  return {
    source: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -4 ${W} ${height + 4}" width="${W}" height="${height + 4}"><clipPath id="r"><rect width="${W}" height="14" rx="7"/></clipPath><g clip-path="url(#r)">${segs.filter(p => p.startsWith('<rect')).join('')}</g>${segs.filter(p => !p.startsWith('<rect')).join('')}${legend.join('')}</svg>`,
    alt: used.map(c => `${c.name} ${fmtTok(c.tokens)}`).join(', '),
  }
}

/**
 * The same strip in the terminal: a coloured `█` run per part, the free
 * space as dim `─`, the buffer as `░`, a `│` at auto-compact; a legend under it.
 */
const contextStrip = (ui: UI, d: Data, s: DashSnap) => {
  const { Box } = ui
  const used = s.categories.filter(c => c.kind !== 'deferred')
  const total = Math.max(1, s.ctxMax || used.reduce((n, c) => n + c.tokens, 0))
  const w = Math.max(20, d.cols - 4)
  const ns = used.map(c => c.tokens)
  const rest = Math.max(0, total - ns.reduce((a, b) => a + b, 0))
  const cells = cellsOf(w, [...ns, rest])
  const colorOf = (c: (typeof used)[number], i: number) =>
    c.kind === 'free' ? undefined : c.kind === 'buffer' ? TONE.mark : PALETTE[i % PALETTE.length]
  const chars: Run[] = []
  used.forEach((c, i) => {
    chars.push(...Array.from({ length: cells[i] ?? 0 }, () => ({ text: c.kind === 'free' ? '─' : c.kind === 'buffer' ? '░' : '█', color: colorOf(c, i) })))
  })
  chars.push(...Array.from({ length: cells[used.length] ?? 0 }, () => ({ text: '─' })))
  if (s.autoCompactAt !== undefined) {
    const at = Math.min(chars.length - 1, Math.round((s.autoCompactAt / total) * w))
    if (at >= 0) chars[at] = { text: '│', color: TONE.bad }
  }
  const runs = chars.reduce<Run[]>((out, r) => {
    const prev = out[out.length - 1]
    if (prev !== undefined && prev.color === r.color && prev.text[0] === r.text) prev.text += r.text
    else out.push({ ...r })
    return out
  }, [])
  return (
    <Box flexDirection="column" gap="sm">
      {Runs(ui, runs)}
      <Box flexDirection="row" flexWrap="wrap" gap="md">
        {used.map((c, i) => Legend(ui, keyOf('cleg', c.name, i), colorOf(c, i) ?? TONE.mark, clip(c.name, 22), fmtTok(c.tokens)))}
      </Box>
    </Box>
  )
}

export const Context = (ui: UI, d: Data) => {
  const { Box, Text, Svg } = ui
  const s = d.snap
  const st = d.stats
  if (s === null) return Dim(ui, 'Немає знімка — натисніть ↻.')
  const total = Math.max(1, s.ctxMax)
  const cacheBase = st.tokens.input + st.tokens.cacheRead + st.tokens.cacheWrite

  return (
    <Box flexDirection="column">
      <Box flexDirection="row" flexWrap="wrap" marginTop={1}>
        {Stat(ui, 'ctx-pct', 'Заповнено', `${s.ctx.percent ?? pct(s.ctxTotal, total)}%`, `вікно ${fmtTok(s.ctx.window)}`, ctxColor(s.ctx.percent))}
        {Stat(ui, 'ctx-tok', 'Токенів', fmtTok(s.ctx.tokens ?? s.ctxTotal), 'зараз у контексті')}
        {Stat(ui, 'ctx-cache', 'Кеш', `${pct(st.tokens.cacheRead, cacheBase)}%`, 'входу з кешу', 'success')}
        {Stat(ui, 'ctx-cmp', 'Стиснень', String(st.compactions), s.autoCompactAt !== undefined ? `поріг ${fmtTok(s.autoCompactAt)}` : 'авто вимкнено')}
      </Box>

      {Section(ui, 'Склад контексту', undefined, (
        <Box flexDirection="column">
          {Svg !== undefined && isApp(ui, d)
            ? (() => {
                const svg = contextSvg(s)
                return <Svg source={svg.source} alt={svg.alt} />
              })()
            : contextStrip(ui, d, s)}
          {s.categories.map((c, i) => (
            <Box key={keyOf('cat', c.name, i)} flexDirection="row" gap={1}>
              <Box flexGrow={1} flexShrink={1}>
                <Text wrap="truncate-end" dimColor={c.kind !== 'used'}>
                  {c.name}
                </Text>
              </Box>
              {Meter(ui, pct(c.tokens, total), Math.max(6, Math.min(20, d.cols - 34)), c.kind === 'used' ? 'claude' : 'inactive')}
              <Box width={6} justifyContent="flex-end">
                <Text tabular>{fmtTok(c.tokens)}</Text>
              </Box>
              <Box width={5} justifyContent="flex-end">
                <Text dimColor size="footnote" tabular>
                  {pct(c.tokens, total)}%
                </Text>
              </Box>
            </Box>
          ))}
          {Dim(ui, 'тьмяні рядки — вільне місце, запас і схеми, що підвантажуються на вимогу')}
        </Box>
      ))}
    </Box>
  )
}

// ── Prompt cache ────────────────────────────────────────────────────────────

/** How long the prompt cache lives after the last model request. */
export const CACHE_TTL = 60 * 60 * 1000

/** When the main loop last finished a model turn, or undefined before any. */
const lastTurnEnd = (events: DashEvent[]): number | undefined => {
  let end: number | undefined
  for (const e of events) if (e.kind === 'turn' && !e.isSub) end = Math.max(end ?? 0, e.at + (e.ms ?? 0))
  return end
}

/** `кеш ще 37 хв`, `кеш скинуто`, or undefined before the first turn. */
export const cacheText = (events: DashEvent[], now: number): string | undefined => {
  const end = lastTurnEnd(events)
  if (end === undefined) return undefined
  const left = end + CACHE_TTL - now
  return left > 0 ? `кеш ще ${Math.ceil(left / 60_000)} хв` : 'кеш скинуто'
}

// ── Timeline: one entry per request ─────────────────────────────────────────

type Req = {
  at: number
  text: string
  end?: number
  gap?: number
  items: DashEvent[]
  errors: number
  tokens: number
}

/** A prompt's first line, its pasted blocks shown as 📋. */
const promptText = (label: string): string =>
  label
    .replace(/<pasted_content[^>]*>?\s*/g, '📋 ')
    .replace(/<\/pasted_content>?/g, '')
    .trim()

/**
 * The events cut at each prompt; what came before the first one is left out.
 * Work that starts over an hour after the request's last activity belongs to
 * a prompt the mod did not see (it was not loaded), so it opens an entry of
 * its own rather than stretching the old one.
 */
const requests = (events: DashEvent[]): Req[] => {
  const out: Req[] = []
  let cur: Req | undefined
  let last = 0
  const open = (at: number, text: string) => {
    const prev = out[out.length - 1]
    cur = { at, text, items: [], errors: 0, tokens: 0 }
    if (prev !== undefined) cur.gap = at - Math.max(prev.end ?? prev.at, last)
    out.push(cur)
    last = at
  }
  for (const e of [...events].sort((a, b) => a.at - b.at)) {
    if (e.kind === 'prompt') {
      open(e.at, promptText(e.label))
      continue
    }
    if (cur === undefined) continue
    if (e.kind !== 'session' && e.at - last > CACHE_TTL) open(e.at, '(запит не записано)')
    const r = cur as Req
    if (e.isError) r.errors += 1
    if (e.kind === 'turn' && !e.isSub) {
      r.end = Math.max(r.end ?? 0, e.at + (e.ms ?? 0))
      r.tokens += e.tokens ?? 0
    } else if (e.kind !== 'turn') {
      r.items.push(e)
    }
    last = Math.max(last, e.at + (e.ms ?? 0))
  }
  return out
}

/** `45 с`, `3 хв`, `2 год`: one unit, so the column stays narrow. */
const fmtShort = (ms: number): string =>
  ms < 1000 ? '<1 с' : ms < 60_000 ? `${Math.round(ms / 1000)} с` : ms < 3_600_000 ? `${Math.round(ms / 60_000)} хв` : `${Math.round(ms / 3_600_000)} год`

/** Green under a minute, yellow under ten, orange past that. */
const durColor = (ms: number): string => (ms < 60_000 ? 'success' : ms < 600_000 ? 'warning' : 'claude')

/** `Bash ×6 · Read ×3 · скіл X · агент Y` */
const summary = (r: Req): string => {
  const tools = new Map<string, number>()
  const extra: string[] = []
  for (const e of r.items) {
    if (e.kind === 'skill') extra.push(`скіл ${e.label}`)
    else if (e.kind === 'agent') extra.push(`агент ${e.label.split(':')[0]}`)
    else if (e.kind === 'compact') extra.push('стиснення')
    else if (e.kind === 'tool' && e.label === 'Skill') continue // its skill is named on its own
    else if (e.kind === 'tool' || e.kind === 'mcp' || e.kind === 'search') {
      const name = e.kind === 'mcp' ? (e.label.split(' › ')[0] ?? e.label) : e.label
      tools.set(name, (tools.get(name) ?? 0) + 1)
    }
  }
  const t = [...tools.entries()].sort((a, b) => b[1] - a[1]).map(([n, k]) => (k > 1 ? `${n} ×${k}` : n))
  return [...t, ...extra].join(' · ') || 'без інструментів'
}

const Journal = (ui: UI, d: Data, reqs: Req[]) => {
  const { Box, Text } = ui
  const shown = reqs.slice(-25)
  // The clock column is as wide as its widest time: `08:44`, or `25.11 17:17`.
  const clockW = Math.max(5, ...shown.map(r => fmtClock(r.at, d.now).length))
  return Section(ui, 'Журнал запитів', shown.length === 0 ? 'ще не було запитів' : 'новіші внизу · тривалість: зелена до хвилини, жовта до 10 хв', shown.map((r, i) => {
    const reset = r.gap !== undefined && r.gap > CACHE_TTL
    const ms = r.end !== undefined ? r.end - r.at : undefined
    const isLast = i === shown.length - 1
    return (
      <Box key={`req-${r.at}`} flexDirection="column" marginTop={i === 0 ? 0 : 1}>
        <Box flexDirection="row" gap={1}>
          <Box width={clockW} flexShrink={0}>
            <Text dimColor tabular wrap="truncate-end">
              {fmtClock(r.at, d.now)}
            </Text>
          </Box>
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="truncate-end">{r.text}</Text>
          </Box>
          <Box width={6} flexShrink={0} justifyContent="flex-end">
            <Text color={ms !== undefined ? durColor(ms) : 'inactive'} size="footnote" tabular wrap="truncate-end">
              {ms !== undefined ? fmtShort(ms) : isLast ? '…' : '—'}
            </Text>
          </Box>
        </Box>
        <Box paddingLeft={clockW + 1}>
          <Text dimColor size="footnote" wrap="truncate-end">
            {summary(r)}
          </Text>
        </Box>
        {(r.errors > 0 || reset || r.tokens > 0) && (
          <Box paddingLeft={clockW + 1} flexDirection="row" gap={1}>
            {reset && (
              <Text color="warning" size="footnote">
                ⟳ кеш скинуто: пауза {fmtMs(r.gap)}
              </Text>
            )}
            {r.errors > 0 && (
              <Text color="error" size="footnote">
                ✗ помилок {r.errors}
              </Text>
            )}
            {r.tokens > 0 && (
              <Text dimColor size="footnote">
                вихід {fmtTok(r.tokens)} токенів
              </Text>
            )}
          </Box>
        )}
      </Box>
    )
  }))
}

// ── Timeline: the last request as a waterfall ───────────────────────────────

const Waterfall = (ui: UI, d: Data, reqs: Req[]) => {
  const { Box, Text } = ui
  const r = reqs[reqs.length - 1]
  if (r === undefined) return Section(ui, 'Останній запит', 'ще не було запитів', [])
  const end = r.end ?? d.now
  const span = Math.max(1000, end - r.at)
  const W = Math.max(10, Math.min(60, d.cols - 30))
  const rows = r.items.filter(e => e.kind !== 'compact' && e.kind !== 'session').slice(-25)
  const toolMs = rows.filter(e => !e.isSub && e.kind !== 'agent').reduce((n, e) => n + (e.ms ?? 0), 0)

  return (
    <Box flexDirection="column">
      {Section(ui, 'Останній запит', `${fmtClock(r.at, d.now)} · ${r.end !== undefined ? fmtMs(span) : `триває ${fmtMs(span)}`}`, (
        <Text wrap="truncate-end">{r.text}</Text>
      ))}
      <Box flexDirection="column" marginTop={1}>
        {rows.length === 0 && Dim(ui, 'інструменти не викликались')}
        {rows.map((e, i) => {
          const from = Math.min(W - 1, Math.floor(((e.at - r.at) / span) * W))
          const len = e.ms === undefined ? 1 : Math.max(1, Math.min(W - from, Math.round((e.ms / span) * W)))
          const color = e.isError ? 'error' : KIND_THEME[e.kind] ?? 'claude'
          return (
            <Box key={keyOf('wf', e.id, i)} flexDirection="row" gap={1}>
              <Box width={14}>
                <Text wrap="truncate-end" dimColor={e.isSub}>
                  {e.isSub ? '↳ ' : ''}
                  {e.kind === 'mcp' ? (e.label.split(' › ')[1] ?? e.label) : e.label}
                </Text>
              </Box>
              <Text mono>
                <Text dimColor>{'─'.repeat(from)}</Text>
                <Text color={color}>{e.ms === undefined ? '●' : '█'.repeat(len)}</Text>
                <Text dimColor>{'─'.repeat(Math.max(0, W - from - len))}</Text>
              </Text>
              <Box width={8} justifyContent="flex-end">
                <Text dimColor size="footnote" tabular>
                  {e.ms !== undefined ? fmtMs(e.ms) : ''}
                </Text>
              </Box>
            </Box>
          )
        })}
      </Box>
      {rows.length > 0 &&
        Dim(ui, `інструменти ${fmtMs(toolMs)} · модель та інше ~${fmtMs(Math.max(0, span - toolMs))}${r.errors > 0 ? ` · помилок ${r.errors}` : ''}`)}
    </Box>
  )
}

// ── Timeline: the first request, what the session is about ──────────────────

const FIRST_SHOWN = 2000
/** The chat's own prompt bubble: a grey fill with no visible edge, the command in blue. */
const BUBBLE = { fill: '#8A8F9833', command: '#6AA6F8' } as const

const FirstRequest = (ui: UI, d: Data) => {
  const { Box, Text } = ui
  const f = d.stats.first
  const at = f?.at ?? d.snap?.startedAt
  const when = at === undefined ? undefined : f?.at === undefined ? `${fmtClock(at, d.now)}, початок сесії` : fmtClock(at, d.now)
  const full = f === undefined ? '' : promptText(f.text)
  const text = full.length > FIRST_SHOWN ? `${full.slice(0, FIRST_SHOWN - 1)}…` : full
  // A leading slash command is drawn in blue, as the chat draws it.
  const cmd = /^\/[\w:.-]+/.exec(text)?.[0]
  const body =
    f === undefined ? (
      Dim(ui, 'перший запит ще не знайдено: він зʼявиться після наступного')
    ) : cmd === undefined ? (
      <Text wrap="wrap">{text}</Text>
    ) : (
      <Text wrap="wrap">
        <Text color={BUBBLE.command}>{cmd}</Text>
        {text.slice(cmd.length)}
      </Text>
    )
  const title = d.snap?.title
  if (d.surface === 'terminal') {
    return (
      <Box flexDirection="column">
        {Section(ui, 'Перший запит', when, body)}
        {title !== undefined && (
          <Box marginTop={1}>
            <Text dimColor size="footnote">
              Назва сесії:{' '}
            </Text>
            <Text color="success">{title}</Text>
          </Box>
        )}
      </Box>
    )
  }
  return (
    <Box flexDirection="column" gap="sm" marginTop="md">
      <Box flexDirection="row" alignItems="center" gap="md">
        <Text weight="semibold">Перший запит</Text>
        {when !== undefined && (
          <Text dimColor size="footnote">
            {when}
          </Text>
        )}
      </Box>
      <Box paddingX="lg" paddingY="md" backgroundColor={BUBBLE.fill} borderStyle="round" borderColor={BUBBLE.fill}>
        {body}
      </Box>
      {title !== undefined && (
        <Text size="footnote">
          <Text dimColor>Назва сесії: </Text>
          <Text color="success">{title}</Text>
        </Text>
      )}
    </Box>
  )
}

const SUBTABS = [
  ['first', 'Перший запит'],
  ['journal', 'Журнал'],
  ['last', 'Останній запит'],
] as const

const viewOf = (d: Data) => (d.timelineView === 'last' ? 'last' : d.timelineView === 'first' ? 'first' : 'journal')

export const Timeline = (ui: UI, d: Data, acts: Acts) => {
  const { Box, Button, Text } = ui
  const reqs = requests(d.events)
  const cache = cacheText(d.events, d.now)
  return (
    <Box flexDirection="column">
      <Box flexDirection="row" gap={2} marginTop={1} flexWrap="wrap" alignItems="center">
        {/*
          Second-level tabs, so they do not read as the tabs above. The terminal
          draws them unframed in ‹ ›; the app, where every Button is a native
          one, groups them in a rounded frame like a segmented control.
        */}
        {d.surface === 'terminal' ? (
          <Box flexDirection="row" gap={2}>
            {SUBTABS.map(([id, label]) => (
              <Button key={`tlv-${id}`} plain onPress={() => acts.setTimelineView(id)}>
                {viewOf(d) === id ? (
                  <Text color="claude" weight="semibold">
                    ‹ {label} ›
                  </Text>
                ) : (
                  <Text dimColor>‹ {label} ›</Text>
                )}
              </Button>
            ))}
          </Box>
        ) : (
          <Box flexDirection="row" gap={1} borderStyle="round" borderColor="inactive" paddingX={1}>
            {SUBTABS.map(([id, label]) => (
              <Button
                key={`tlv-${id}`}
                label={label}
                variant={viewOf(d) === id ? 'primary' : 'secondary'}
                dimColor={viewOf(d) === id ? undefined : true}
                onPress={() => acts.setTimelineView(id)}
              />
            ))}
          </Box>
        )}
        {cache !== undefined && Dim(ui, 'кеш живе годину після останнього запиту')}
      </Box>
      {viewOf(d) === 'last' ? Waterfall(ui, d, reqs) : viewOf(d) === 'first' ? FirstRequest(ui, d) : Journal(ui, d, reqs)}
      {d.stats.backfilled > 0 && Dim(ui, `${d.stats.backfilled} викликів були до підключення мода — у журналі їх немає`)}
    </Box>
  )
}

// ── The same, as text: /dash where no pane is drawn ─────────────────────────

/**
 * The session in a few lines of plain text: the header, the counts, the most
 * used tools and the last requests, oldest first. For a client that shows the
 * transcript but draws no mod (the app over Remote Control).
 */
export const textReport = (d: Pick<Data, 'snap' | 'stats' | 'events' | 'now'>): string => {
  const s = d.snap
  const st = d.stats
  const calls = Object.values(st.tools).reduce((n, t) => n + t.n, 0)
  const errors = Object.values(st.tools).reduce((n, t) => n + t.errors, 0)
  const cache = cacheText(d.events, d.now)
  const top = Object.entries(st.tools)
    .sort((a, b) => b[1].n - a[1].n)
    .slice(0, 6)
    .map(([name, t]) => `${name} ×${t.n}`)
  const head = [
    `📊 Сесія · ${s?.model ?? '—'}`,
    s ? `з ${fmtClock(s.startedAt, d.now)}, ${fmtMs(d.now - s.startedAt)}` : undefined,
    s?.costUsd !== undefined ? fmtUsd(s.costUsd) : undefined,
  ].filter(Boolean)
  const lines = [
    ...(s?.title !== undefined ? [`**${s.title}**`] : []),
    head.join(' · '),
    [`контекст ${s?.ctx.percent ?? '—'}%`, cache].filter(Boolean).join(' · '),
    `інструментів ${calls}${errors > 0 ? ` (помилок ${errors})` : ''} · скілів ${Object.keys(st.skills).length} · MCP ${Object.keys(st.mcp).length} · агентів ${st.agents.length}`,
  ]
  if (top.length > 0) lines.push(`найчастіші: ${top.join(' · ')}`)
  const reqs = requests(d.events).slice(-8)
  if (reqs.length > 0) {
    lines.push('', 'Останні запити (новіші внизу):')
    reqs.forEach((r, i) => {
      const dur = r.end !== undefined ? fmtShort(r.end - r.at) : i === reqs.length - 1 ? 'триває' : '—'
      const reset = r.gap !== undefined && r.gap > CACHE_TTL ? '⟳ ' : ''
      lines.push(`- ${reset}${fmtClock(r.at, d.now)} · ${dur} · ${clip(r.text, 60)} — ${clip(summary(r), 80)}`)
    })
    if (reqs.some(r => r.gap !== undefined && r.gap > CACHE_TTL)) lines.push('⟳ — кеш скинуто перед запитом (пауза понад годину)')
  }
  return lines.join('\n')
}

// ── Overview: one list of cards for every surface ───────────────────────────
// What runs out comes first, each on one scale with when it runs out; then
// what happened, as one sentence and one strip. The list of cards and what
// each holds is written once; only three pieces draw differently: a card
// (a framed box in the app, a titled section in the terminal), a track and a
// strip (SVG in the app, coloured characters in the terminal). A new card
// added here shows on both. Colours are fixed hex tones that read on light
// and dark themes alike; the words stay in the theme's own Text colours.

const TONE = {
  ok: '#3FA796',
  warn: '#D9A441',
  bad: '#D9534F',
  cache: '#5B8DEF',
  track: '#8A8F9833',
  mark: '#8A8F98',
}

/** Muted, distinct hues for the tool strip, most used first; the rest share grey. */
const HUES = ['#4E9F8E', '#5B8DEF', '#B784D6', '#D9A441', '#4FB3C8', '#E07A7A', '#8FA35E']
const REST = '#7A7F88'

/** A section card: a faint grey fill and edge, readable on light and dark. */
const CARD = { fill: '#8A8F9812', edge: '#8A8F9829' }

const toneOf = (p: number | undefined) => (p === undefined ? TONE.mark : p >= 85 ? TONE.bad : p >= 60 ? TONE.warn : TONE.ok)

/** Graphics where the surface draws SVG; characters in the terminal. */
const isApp = (ui: UI, d: Data) => ui.Svg !== undefined && d.surface !== 'terminal'

/** One rounded track, filled to `percent`, with an optional tick at `mark` (0–100). */
const trackSvg = (w: number, percent: number, color: string, mark?: number): string => {
  const fill = Math.max(0, Math.min(w, Math.round((percent / 100) * w)))
  const tick =
    mark !== undefined && mark > 0 && mark < 100
      ? `<rect x="${Math.round((mark / 100) * w) - 1}" y="0" width="2" height="14" rx="1" fill="${TONE.mark}"/>`
      : ''
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="14" viewBox="0 0 ${w} 14">` +
    `<rect x="0" y="4" width="${w}" height="6" rx="3" fill="${TONE.track}"/>` +
    (fill > 0 ? `<rect x="0" y="4" width="${Math.max(6, fill)}" height="6" rx="3" fill="${color}"/>` : '') +
    tick +
    '</svg>'
  )
}

/** Segments in proportion to `parts`, a 2px gap between them. */
const stripSvg = (w: number, parts: { n: number; color: string }[]): string => {
  const total = parts.reduce((sum, p) => sum + p.n, 0) || 1
  const gap = 2
  const usable = w - gap * Math.max(0, parts.length - 1)
  let x = 0
  const rects = parts.map(p => {
    const pw = Math.max(3, (p.n / total) * usable)
    const r = `<rect x="${x.toFixed(1)}" y="0" width="${pw.toFixed(1)}" height="10" rx="2" fill="${p.color}"/>`
    x += pw + gap
    return r
  })
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="10" viewBox="0 0 ${w} 10">${rects.join('')}</svg>`
}

/**
 * `width` cells shared out in proportion to `ns` (largest remainder); every
 * part above zero keeps at least one cell, so a sliver still shows.
 */
export const cellsOf = (width: number, ns: number[]): number[] => {
  const total = ns.reduce((a, b) => a + b, 0)
  if (total <= 0 || width <= 0) return ns.map(() => 0)
  const raw = ns.map(n => (n / total) * width)
  const out = ns.map((n, i) => (n > 0 ? Math.max(1, Math.floor(raw[i] ?? 0)) : 0))
  let left = width - out.reduce((a, b) => a + b, 0)
  const order = raw.map((r, i) => ({ i, f: r - Math.floor(r) })).sort((a, b) => b.f - a.f)
  for (const { i } of order) {
    if (left <= 0) break
    if ((ns[i] ?? 0) > 0) {
      out[i] = (out[i] ?? 0) + 1
      left--
    }
  }
  while (left < 0) {
    const j = out.indexOf(Math.max(...out))
    if ((out[j] ?? 0) <= 1) break
    out[j] = (out[j] ?? 0) - 1
    left++
  }
  return out
}

/** A run of one character in one colour; no colour draws it dim. */
type Run = { text: string; color?: string }

const Runs = (ui: UI, runs: Run[]) => {
  const { Text } = ui
  return (
    <Text mono>
      {runs
        .filter(r => r.text.length > 0)
        .map((r, i) =>
          r.color === undefined ? (
            <Text key={`run-${i}`} dimColor>
              {r.text}
            </Text>
          ) : (
            <Text key={`run-${i}`} color={r.color}>
              {r.text}
            </Text>
          ),
        )}
    </Text>
  )
}

/** A track: SVG in the app; `━` filled, `─` left and `│` at the mark in the terminal. */
const Track = (ui: UI, d: Data, percent: number, color: string, alt: string, mark?: number) => {
  const { Svg } = ui
  if (Svg !== undefined && isApp(ui, d)) {
    const w = Math.max(120, Math.min(300, Math.round(d.cols * 2.6)))
    return <Svg source={trackSvg(w, percent, color, mark)} alt={alt} width={w} height={14} />
  }
  const w = Math.max(10, Math.min(30, d.cols - 40))
  const filled = Math.max(0, Math.min(w, Math.round((percent / 100) * w)))
  const at = mark !== undefined && mark > 0 && mark < 100 ? Math.min(w - 1, Math.round((mark / 100) * w)) : -1
  const runs: Run[] = []
  for (let i = 0; i < w; i++) {
    const r: Run = i === at ? { text: '│', color: TONE.mark } : i < filled ? { text: '━', color } : { text: '─' }
    const prev = runs[runs.length - 1]
    if (prev !== undefined && prev.color === r.color && i !== at && i - 1 !== at) prev.text += r.text
    else runs.push(r)
  }
  return Runs(ui, runs)
}

/** A strip of parts: SVG in the app; `█` runs in the terminal, `width` cells wide. */
const Strip = (ui: UI, d: Data, parts: { n: number; color: string }[], alt: string) => {
  const { Svg } = ui
  if (Svg !== undefined && isApp(ui, d)) {
    const w = Math.max(160, Math.min(520, Math.round(d.cols * 5)))
    return <Svg source={stripSvg(w, parts)} alt={alt} width={w} height={10} />
  }
  const cells = cellsOf(Math.max(10, d.cols - 4), parts.map(p => p.n))
  return Runs(ui, parts.map((p, i) => ({ text: '█'.repeat(cells[i] ?? 0), color: p.color })))
}

/** A card: framed in the app, a titled section in the terminal. */
const Card = (ui: UI, d: Data, key: string, title: string, hint: string | undefined, body: RenderElement | RenderElement[]) => {
  const { Box, Text } = ui
  const app = isApp(ui, d)
  return (
    <Box
      key={key}
      flexDirection="column"
      gap={app ? 'sm' : 0}
      paddingX={app ? 'lg' : 0}
      paddingY={app ? 'md' : 0}
      {...(app ? { backgroundColor: CARD.fill, borderStyle: 'round' as const, borderColor: CARD.edge } : {})}
    >
      <Box flexDirection="row" alignItems="center" gap="md">
        <Text weight="semibold">{title}</Text>
        {hint !== undefined && (
          <Text dimColor size="footnote">
            {hint}
          </Text>
        )}
      </Box>
      {body}
    </Box>
  )
}

/** A figure over its label. */
const Figure = (ui: UI, key: string, label: string, value: string) => {
  const { Box, Text } = ui
  return (
    <Box key={key} flexDirection="column" minWidth={12}>
      <Text weight="medium" tabular>
        {value}
      </Text>
      <Text dimColor size="footnote">
        {label}
      </Text>
    </Box>
  )
}

/** A legend entry: a coloured square, a name and its figure. */
const Legend = (ui: UI, key: string, color: string, name: string, value: string, extra?: RenderElement) => {
  const { Text } = ui
  return (
    <Text key={key}>
      <Text color={color}>■ </Text>
      <Text size="footnote">{name} </Text>
      <Text size="footnote" weight="medium" tabular>
        {value}
      </Text>
      {extra}
    </Text>
  )
}

const clockOf = (iso: string | undefined, now: number): string | undefined => {
  if (iso === undefined) return undefined
  const at = Date.parse(iso)
  return Number.isFinite(at) ? fmtClock(at, now) : undefined
}

type Reserve = {
  key: string
  label: string
  percent: number
  value: string
  valueTone?: string
  tone: string
  note: string
  mark?: number
}

const reserves = (d: Data): Reserve[] => {
  const s = d.snap
  const out: Reserve[] = []
  const p = s?.ctx.percent
  out.push({
    key: 'ctx',
    label: 'Контекст',
    percent: p ?? 0,
    value: p === undefined ? '—' : `${p}%`,
    tone: toneOf(p),
    mark: s?.autoCompactAt !== undefined && s.ctx.window > 0 ? (s.autoCompactAt / s.ctx.window) * 100 : undefined,
    note: s
      ? `${fmtTok(s.ctx.tokens)} з ${fmtTok(s.ctx.window)}${s.autoCompactAt !== undefined ? `, стиснення на ${fmtTok(s.autoCompactAt)}` : ''}`
      : 'ще не прочитано',
  })

  const end = lastTurnEnd(d.events)
  const left = end === undefined ? undefined : end + CACHE_TTL - d.now
  if (left === undefined) {
    out.push({ key: 'cache', label: 'Кеш', percent: 0, value: '—', tone: TONE.cache, note: 'зʼявиться після першої відповіді' })
  } else if (left <= 0) {
    out.push({
      key: 'cache',
      label: 'Кеш',
      percent: 0,
      value: 'скинуто',
      valueTone: 'warning',
      tone: TONE.cache,
      note: 'наступний запит прочитає контекст наново',
    })
  } else {
    out.push({
      key: 'cache',
      label: 'Кеш',
      percent: (left / CACHE_TTL) * 100,
      value: `${Math.ceil(left / 60_000)} хв`,
      tone: TONE.cache,
      note: `згасне о ${fmtClock(d.now + left, d.now)}`,
    })
  }

  for (const r of s?.rateLimits ?? []) {
    const when = clockOf(r.resetsAt, d.now)
    out.push({
      key: `rl-${r.kind}`,
      label: r.kind === 'five_hour' ? '5 годин' : r.kind === 'seven_day' ? '7 днів' : r.kind === 'spend_limit' ? 'Витрати' : r.kind,
      percent: r.percentUsed,
      value: `${r.percentUsed}%`,
      tone: toneOf(r.percentUsed),
      note: when !== undefined ? `оновиться ${when}` : 'ліміт використання',
    })
  }
  return out
}

export const Overview = (ui: UI, d: Data, acts: Acts) => {
  const { Box, Text, Button } = ui
  const app = isApp(ui, d)
  const s = d.snap
  const st = d.stats

  const calls = Object.values(st.tools).reduce((n, t) => n + t.n, 0)
  const errors = Object.values(st.tools).reduce((n, t) => n + t.errors, 0)
  const servers = new Set([
    ...(s?.mcpTools ?? []).map(t => t.server),
    ...(s?.tools ?? []).filter(t => t.mcp).map(t => mcpServerOf(t.name) ?? t.name),
  ])
  const ranked = Object.entries(st.tools).sort((a, b) => b[1].n - a[1].n)
  const top = ranked.slice(0, HUES.length)
  const restN = ranked.slice(HUES.length).reduce((n, [, t]) => n + t.n, 0)
  const parts = [
    ...top.map(([name, t], i) => ({ name, n: t.n, errors: t.errors, color: HUES[i] ?? REST })),
    ...(restN > 0 ? [{ name: `інші (${ranked.length - top.length})`, n: restN, errors: 0, color: REST }] : []),
  ]
  const nameOf = (n: string) => (n.startsWith('mcp__') ? mcpToolOf(n) : n)

  return (
    <Box flexDirection="column" gap="lg" marginTop="md">
      {s?.title !== undefined && (
        <Text size="heading" weight="semibold" color="success" wrap="truncate-end">
          {s.title}
        </Text>
      )}

      {Card(ui, d, 'card-reserve', 'Запас сесії', undefined, reserves(d).map(r => (
        <Box key={`res-${r.key}`} flexDirection="row" alignItems="center" gap="md">
          <Box width={10}>
            <Text>{r.label}</Text>
          </Box>
          {Track(ui, d, r.percent, r.tone, `${r.label}: ${r.value}`, r.mark)}
          <Box width={7} justifyContent="flex-end">
            <Text weight="medium" tabular color={r.valueTone}>
              {r.value}
            </Text>
          </Box>
          <Box flexShrink={1}>
            <Text dimColor size="footnote" wrap="truncate-end">
              {r.note}
            </Text>
          </Box>
        </Box>
      )))}

      {Card(ui, d, 'card-activity', 'Діяльність', undefined, [
        <Text key="act-sentence" wrap="wrap">
          {plural(st.prompts, 'запит', 'запити', 'запитів')}, {plural(st.turns, 'хід', 'ходи', 'ходів')},{' '}
          {plural(calls, 'виклик', 'виклики', 'викликів')} інструментів
          {errors > 0 && <Text color="warning">, {plural(errors, 'помилка', 'помилки', 'помилок')}</Text>}
          {st.compactions > 0 && `, ${plural(st.compactions, 'стиснення', 'стиснення', 'стиснень')} контексту`}
        </Text>,
        <Box key="act-figures" flexDirection="row" flexWrap="wrap" gap="lg">
          {Figure(ui, 'fig-skills', `скілів із ${s?.skillsTotal ?? '—'}`, String(Object.keys(st.skills).length))}
          {Figure(ui, 'fig-mcp', 'MCP-серверів', String(servers.size))}
          {Figure(ui, 'fig-agents', 'агентів', String(st.agents.length))}
        </Box>,
      ])}

      {Card(
        ui,
        d,
        'card-tools',
        'Інструменти',
        parts.length === 0 ? 'ще не викликались' : 'частка викликів',
        parts.length === 0
          ? []
          : [
              <Box key="tools-strip">{Strip(ui, d, parts, parts.map(p => `${p.name} ${p.n}`).join(', '))}</Box>,
              <Box key="tools-legend" flexDirection="row" flexWrap="wrap" gap="md">
                {parts.map((p, i) =>
                  Legend(
                    ui,
                    keyOf('leg', p.name, i),
                    p.color,
                    nameOf(p.name),
                    String(p.n),
                    p.errors > 0 ? (
                      <Text size="footnote" color="warning">
                        {' '}
                        ✗{p.errors}
                      </Text>
                    ) : undefined,
                  ),
                )}
              </Box>,
            ],
      )}

      {Card(ui, d, 'card-tokens', 'Токени', 'з підключення мода', (
        <Box flexDirection="row" flexWrap="wrap" gap="lg">
          {Figure(ui, 'tok-in', 'вхід', fmtTok(st.tokens.input))}
          {Figure(ui, 'tok-out', 'вихід', fmtTok(st.tokens.output))}
          {Figure(ui, 'tok-read', 'з кешу', fmtTok(st.tokens.cacheRead))}
          {Figure(ui, 'tok-write', 'у кеш', fmtTok(st.tokens.cacheWrite))}
        </Box>
      ))}

      {s !== null &&
        Card(ui, d, 'card-about', 'Про сесію', undefined, [
          <Box key="about-line" flexDirection="row" alignItems="center" gap="md" flexWrap="wrap">
            <Text dimColor size="footnote">
              {s.sessionId.slice(0, 8)}, Claude Code {s.version}, {s.repo ?? 'не git'}
            </Text>
            <Button
              key="about-toggle"
              label={d.aboutOpen ? 'сховати теку' : 'показати теку'}
              plain
              dimColor
              onPress={() => acts.toggleAbout()}
            />
          </Box>,
          ...(d.aboutOpen
            ? [
                <Text key="about-cwd" dimColor size="footnote" wrap={app ? 'wrap' : 'truncate-start'}>
                  {s.cwd}
                </Text>,
              ]
            : []),
        ])}
    </Box>
  )
}
