#!/usr/bin/env node
// Збирає сирі дані для огляду роботи за період через cc-conversation-search.
// Використання:
//   node day_review.mjs --since 2026-11-09 --until 2026-11-11 [--project <шлях>|all] [--max 30]
// --project: тека проєкту (за замовчуванням — поточна); "all" — усі проєкти.
// Вивід: по кожній сесії — id, проміжок, проєкт, кількість повідомлень, запити користувача,
// ключові відповіді агента (MR, закриття сесії, підсумки). Лише читання.
import { execFileSync } from 'node:child_process';
import path from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, arr) => {
  if (a.startsWith('--')) acc.push([a.slice(2), arr[i + 1] && !arr[i + 1].startsWith('--') ? arr[i + 1] : true]);
  return acc;
}, []));
const since = args.since, until = args.until || since;
if (!since) { console.error('Потрібно --since YYYY-MM-DD [--until YYYY-MM-DD]'); process.exit(2); }
const maxPerSession = Number(args.max || 30);

// Ключ теки проєкту так, як Claude Code називає теки в ~/.claude/projects: усе, крім літер і цифр, → "-".
const projectKey = p => p.replace(/[^A-Za-z0-9]/g, '-').toLowerCase();
const want = args.project === 'all' ? null : projectKey(path.resolve(args.project || process.cwd()));

function run(cmdArgs) {
  try {
    return execFileSync('cc-conversation-search', cmdArgs, { encoding: 'utf8', maxBuffer: 512 * 1024 * 1024 });
  } catch (e) {
    const out = String(e.stdout || '') + String(e.stderr || '');
    if (/WinError 3|cannot find the path/i.test(out)) {
      console.error('ПОМИЛКА ІНДЕКСАЦІЇ (WinError 3): шлях до файлу розмови довший за 260 символів.');
      console.error('Див. розділ «Довгі шляхи Windows» у SKILL.md. Тимчасово: додати --no-index (дані можуть бути застарілими).');
    } else if (/ENOENT/.test(String(e.code)) || /not recognized|not found/i.test(out)) {
      console.error('Утиліта cc-conversation-search не знайдена. Див. розділ «Залежності» у SKILL.md.');
    } else console.error(out || e.message);
    process.exit(1);
  }
}

const listArgs = ['list', '--since', since, '--until', until, '--limit', '500', '--json'];
if (args['no-index']) listArgs.push('--no-index');
const sessions = JSON.parse(run(listArgs) || '[]');

const dirOf = s => path.basename(path.dirname(s.conversation_file)).toLowerCase();
const mine = sessions.filter(s => !want || dirOf(s).startsWith(want));
const others = sessions.filter(s => want && !dirOf(s).startsWith(want));

const NOISE = [/^Base directory for this skill/, /^\[Image/, /^This session is being continued/,
  /^Caveat:/, /^\[\{/, /^\[Request interrupted/, /^<task-notification/];
const KEY_ASSISTANT = /MR !?\d+|merge request|Сесію закрито|Закрив сесію|закомічено|запушено|Конфлікт|Готово|Зроблено/i;
const clean = t => (t || '').replace(/<([a-z-]+)[^>]*>[\s\S]*?<\/\1>/gi, '').replace(/\s+/g, ' ').trim();
const inPeriod = ts => ts.slice(0, 10) >= since && ts.slice(0, 10) <= until;

const sorted = mine.sort((a, b) => a.first_message_at.localeCompare(b.first_message_at));
for (const s of sorted) {
  const tree = JSON.parse(run(['tree', s.session_id, '--json']));
  const user = [], key = [];
  const walk = n => {
    if (n.timestamp && inPeriod(n.timestamp) && !n.is_tool_noise) {
      const t = clean(n.full_content);
      if (t.length > 15 && !NOISE.some(r => r.test(t)) && !t.startsWith('[Tool:')) {
        const line = `${n.timestamp.slice(5, 16).replace('T', ' ')} ${t.slice(0, n.message_type === 'user' ? 260 : 220)}`;
        if (n.message_type === 'user') user.push(line);
        else if (KEY_ASSISTANT.test(t)) key.push(line);
      }
    }
    (n.children || []).forEach(walk);
  };
  (tree.tree || []).forEach(walk);
  console.log(`\n=== ${s.session_id}`);
  console.log(`проміжок: ${s.first_message_at.slice(0, 16)} → ${s.last_message_at.slice(0, 16)} · повідомлень: ${s.message_count} · тека: ${dirOf(s)}`);
  console.log('-- запити користувача:');
  user.slice(0, maxPerSession).forEach(l => console.log('  U ' + l));
  if (user.length > maxPerSession) console.log(`  … ще ${user.length - maxPerSession}`);
  console.log('-- ключові відповіді агента (останні):');
  key.slice(-4).forEach(l => console.log('  A ' + l));
}
if (others.length) {
  console.log('\n=== інші проєкти за період (не розбирались):');
  others.forEach(s => console.log(`  ${s.session_id} · ${s.first_message_at.slice(0, 16)} · ${dirOf(s)}`));
}
if (!mine.length) console.log('\nСесій цього проєкту за період немає.');
