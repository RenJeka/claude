# WIP: PDF за стилями шрифтів (гілка `wip/pdf-styles`)

Стан на 2026-12-03. Робоча (розгорнута в Skills Manager) версія — `main` 207a5e1. Ця гілка — **не розгортати**, доки не пройдено «Готово, коли».

## Навіщо

Книги з версткою Head First (рукописні примітки, схеми з дрібних картинок, врізки) розбивались погано:
примітки ставали заголовками, підписи схем — кодом, губилось перше речення глави, рисунки — шматками.
Запит — від сесії `texttospeach-70` (власник у курсі). Разовий скрипт тієї сесії й розбір:
`C:\Users\dell\Documents\TTS-books\_pdf-notes\` (теку `hfsa-2024` не перезаписувати).

## Що вже зроблено в `book_split.py` (розділ PDF)

| Пункт | Як |
|---|---|
| а) стилі шрифтів по книзі | `_classify_styles`: стиль = шрифт + розмір; `text` (довгі рядки ≈ основного розміру), `heading` (більший, на лівому полі чи по центру ≥ 60 % рядків), `note` (більший деінде — примітки, декор), `small` (дрібні мітки, таблиці), `mono` (код), `band` (колонтитули) |
| б) код | моноширинний ≈ основного розміру; мітки в рамці рисунка — до рисунка |
| в) обкладинка глави | вступний абзац іншим шрифтом — `text` (довгі рядки); короткий напис поверх картинки — до рисунка |
| г) відповіді й кросворди | `_answer_page`: колонтитул «… solution(s)» або великий заголовок ≤ 5 слів з solution/crossword; кількість пропущених — у попередженнях |
| ґ) рисунки без підпису | `_clusters`: картинки + векторна графіка + примітки + мітки поруч (8 pt), близькі групи злиті (32 pt); основний текст на вирізці зафарбовано білим (він уже в абзацах) |
| д) абзаци | склеювання між блоками й через рисунок посеред речення |
| — | бічна врізка праворуч (Q&A) — після основного тексту сторінки (`_order_key`) |

## Мірило зараз

| Книга | Було (207a5e1) | Стало | Ціль |
|---|---|---|---|
| Head First, гл. 6: заголовків | 437 | 19 | 15–20 ✅ |
| блоків коду | 9 | 4 | 4 ✅ (справжній код с. 228–229; «0» у запиті хибне) |
| перше речення | ❌ | ✅ | ✅ |
| слів (разовий скрипт — 4 009) | — | 4 071 | ≈ 4 000 ✅ |
| check | 0 | 0 | 0 ✅ |
| **FSA PDF проти EPUB, схожість** | min 0,966 / avg 0,996 | **min 0,910** / avg 0,992 | не гірше ❌ |

## Що лишилось

1. **Таблиці FSA зникають (глава 4 −600 слів).** Таблиці 4-1…4-4 (шрифт MyriadPro 9 = `small`) потрапляють у рисунок.
   Спроба «простий прямокутник з текстом — не графіка» не допомогла → причина інша. Перевірити:
   `python -P dev/clus.py <book_split.py> <FSA.pdf> 83 84 85` — яка група й з яких членів. Кандидати:
   залиті клітинки (`re` з fill) без тексту всередині, тонкі лінії-«thin» з мітками `small`, злиття груп на 32 pt.
   Можливе рішення: група — рисунок, лише якщо має картинку або не-прямокутну графіку (криві, лінії під кутом);
   або виключити області `page.find_tables()`.
2. Інші глави FSA з падінням: 20, 16, 27 (0,984–0,985) — після п. 1 перевірити, чи лишилось.
3. Повна Head First: `split` усієї книги, `check`, на око 3–4 вирізки (схема, інфографіка, обкладинка глави).
4. `SKILL.md`: розділ «PDF» (стилі, рисунки-вирізки, пропуск відповідей), крок «PDF: перевір межі за `list`», обмеження; версія 0.4.0 у `plugin.json`.
5. Злити в `main`, запушити, `skills-manager-cli skills update book-chapters-import`, відписати сесії `texttospeach-70` цифрами мірила.

## Як прогнати (Git Bash; `-P`, бо PyMuPDF у пакетах користувача)

```bash
P=/c/projects/claude/plugins/book-chapters-import/skills/book-chapters-import/scripts/book_split.py
DEV=/c/projects/claude/plugins/book-chapters-import/dev
H="/c/Users/dell/Downloads/Gandhi Raju, Richards Mark, Ford  Neal - Head First Software Architecture - 2024.pdf"
F="/c/Users/dell/Downloads/Richards M., Ford N. - Fundamentals of Software Architecture - 2025/Richards M., Ford N. - Fundamentals of Software Architecture - 2025.pdf"
E="/c/Users/dell/Downloads/Richards M., Ford N. - Fundamentals of Software Architecture - 2025/<файл>.epub"
T=<тимчасова тека поза репозиторієм>

# еталони (текст книги — не в git): EPUB-розбиття і стара PDF-версія
python -P $P split "$E" --out $T/out-epub
git -C /c/projects/claude show main:plugins/book-chapters-import/skills/book-chapters-import/scripts/book_split.py > $T/old.py
python -P $T/old.py split "$F" --out $T/out-pdf-old

# Head First, глава 6 (№ 12 у list) — мірило
python -P $P split "$H" --out $T/hf6 --only 12
python -P $DEV/metric.py "$T/hf6/Chapter 06 - Layered Architecture.md"
python -P $P check $T/hf6

# FSA: нова PDF проти EPUB (і стара для порівняння)
python -P $P split "$F" --out $T/out-pdf-new
python -P $DEV/cmp.py $T/out-epub $T/out-pdf-new
python -P $DEV/cmp.py $T/out-epub $T/out-pdf-old | tail -1

# діагностика
python -P $DEV/kinds.py $P "$H" 228 229     # ролі стилів і рядків сторінок
python -P $DEV/clus.py  $P "$F" 83 84       # групи рисунків сторінки
```

Тека результату перед `split` має бути порожньою (старі файли потраплять в архів). Кожен PDF — ≈ 1 хв.

## Готово, коли

- Head First гл. 6: заголовків 15–20, коду 4, перше речення є, ≈ 4 000 слів, check — 0.
- FSA PDF проти EPUB: min ≥ 0,966, avg ≥ 0,996, рисунків 241, check — 0.
