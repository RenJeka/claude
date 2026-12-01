# План переробки тестів — 2026-11-28

## Порція 0 — спільні помічники
- [ ] Фабрика `make_listing(**overrides)` у `tests/factories.py` з типовими значеннями всіх полів `Listing`
- [ ] Фіксований «зараз» для тестів статусу свіжості (підміна часу), щоб тести не залежали від реального годинника

## Порція 1 — переробка тестів без зміни коду
- [ ] tests/test_service.py — повне порівняння `Listing` → перевірка лише `status`, `category` та складу списку; ручні об'єкти → `make_listing`; прибрати моки `parse_category` і `_normalize_price` (внутрішні), підміняти лише `marketplace_client.fetch_listings` і `ai_client.ask_model` · правився у 3 з 3 комітів
- [ ] tests/test_service.py, tests/test_ai_parse.py — тексти помилок → `ERRORS[...]` з `app/messages.py` · правились у комміті про тексти
- [ ] tests/test_ai_parse.py — 4 однакові тести → таблиця випадків
- [ ] tests/test_helpers.py — тести приватних `_normalize_price` / `_is_fresh` → перенести випадки в тести `search_listings` (конвертація валют, межа свіжості 3 дні), файл видалити

## Порція 3 — зміни коду (потребує окремого погодження)
- [ ] Винести рішення про статус у чисту функцію `listing_status(listing, now)`
