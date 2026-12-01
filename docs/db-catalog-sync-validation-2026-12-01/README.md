# AniList catalog sync на PostgreSQL 16 — 2026-12-01

Проверен `upstream/main` **79cb0ebcb331972805149623b3d350b57d295370**, merge PR [#22](https://github.com/Drain-Doglazer/AniFolder/pull/22) (`49cb4d2`). Ветка: `nikita/db-catalog-sync-validation`. Новых документов заданий Никиты после tasks-timmeitam-2026-11-29.md в проверенном docs/ не появилось. Предыдущий [отчёт](../db-validation-2026-11-29/README.md) фиксировал 136 passed и BLOCKED для реального импорта; этот пункт теперь выполнен.

## Результаты

| Проверка | Статус | Факт |
|---|---|---|
| Окружение/миграции | PASS | PostgreSQL **16.16**, Python **3.12.16**, Redis **8.0.5**; реальный Alembic 0001+0002 на новой БД |
| Полный pytest main | PASS | **137 passed**, 22 warnings; 137 collected. Было 136 до #22 |
| Catalog sync тесты | PASS | **15 passed**; новый тест остановки на странице курсора включён |
| Реальный --full --max-pages 80 | PASS | **4000 тайтлов, 80 страниц, exit 0, 167.813 s** |
| Rate limit/HTTP | PASS в наблюдаемом прогоне | 80×200; 0 HTTP400/429/5xx, 0 GraphQL errors; максимум 29 запросов/60s при ответном лимите 30 |
| Целостность | PASS | 4000 уникальных anilist_id, 11032 точных жанровых связей; пропусков, лишних и сиротских связей нет |
| Повторный upsert/переводы/жанры | PASS | Одна реальная страница применена дважды без новых тайтлов/смены ID; title_ru/name_ru сохранены; замена жанров и очистка mal_id проверены |
| Курсор при max-pages/частичном сбое | PASS | Реальный capped import оставил Redis 100→100; локальные apply/fetch failures и остановка по лимиту не продвигают курсор |
| Обычная инкрементальная граница | PASS | UPDATED_AT_DESC, страница с min(updatedAt)<=cursor применена, последующие не запрошены, watermark обновлён |
| Поздние изменения в равной watermark секунде на нескольких страницах | **FAIL, контролируемый edge case** | Часть равной секунды применена, следующая страница не прочитана; курсор повышен, повторный запуск не восстанавливает пропуск |
| Исправление edge case | **BLOCKED / вне разрешённого scope** | Backend не менялся; требуется согласовать политику overlap и регрессию. Проблема не наблюдалась в живом 80-страничном импорте |

Это PR с результатами валидации и воспроизведением риска, не утверждение, что все сценарии безопасны. Общая БД/стенд не использовались; изменения backend, миграций, индексов и range-фильтра годов отсутствуют.

## Подготовка и окружение

Рабочее дерево до начала чистое. origin — Brev1ch/AniFolder, upstream — Drain-Doglazer/AniFolder. PR #20 принят; #22 влит 2026-12-01. Изучены diff #22, worker, его тесты, docs/database.md и прошлое BLOCKED-заключение.

В /tmp восстановлены отдельные PG16.16 и Python3.12; Redis запущен из распакованных пакетов без системной установки. Все сервисы слушали только loopback на отдельных портах. Системный PostgreSQL и Redis команды не менялись. [Фактические версии/настройки](environment.json), [dependency freeze](dependencies.txt), [миграции](migrations-pg16.txt).

Для pytest использована временная копия backend: две команды DROP заменены SELECT 1 и выбрано отдельное новое имя БД на прогон. [Safety patch](test-fixture-safety.patch). Alembic и savepoint-изоляция сохранены, рабочий conftest не менялся. [Полный pytest](pytest-pg16.txt), [коллекция](test-collection.txt), [15 sync-тестов](catalog-tests-pg16.txt). Число 137 теперь подтверждено кодом main, а не перенесено из ожидания.

## Реальный импорт

Запущен **неизменённый CLI**:

```sh
python -m app.workers.catalog_sync --full --max-pages 80
```

Отдельная БД до запуска содержала 0 anime и только миграционные жанры. В отдельном Redis установлен синтетический прежний watermark=100, чтобы проверить отсутствие его замены при ограниченном --full. Full игнорирует старый курсор для выборки; capped pass обязан оставить Redis без изменения.

[Runner](run_import.py) запускает CLI subprocess, [observer](observe_http.py) добавляет HTTPX event hooks только для наблюдения. Он не меняет GraphQL, HTTP headers/body, REQUEST_INTERVAL=2.1 s, MAX_RETRIES=4, backoff или частоту запросов. Полные исходные payload сохранялись исключительно в /tmp для локального replay; в репозиторий не включены названия/описания 4000 тайтлов и сырые страницы. В [HTTP trace](http-trace.jsonl) — номера страниц, сортировка, публичные числовые Media ID, timing, статусы и rate-limit headers, без Authorization/Cookie/токенов. TLS verification не отключалось; использован системный CA bundle.

[Журнал CLI](import-cli.log), [статистика](import-statistics.json), [runner output](import-runner.log).

Фактически:

- 80 запросов/80 ответов, все **200**, 4000 media received и 4000 anime в БД; GraphQL errors и requests-without-response — 0.
- Время от запуска CLI до завершения мониторинга: **167.813 s**. Это один прогон, не нагрузочная статистика и не p95.
- Минимальный интервал стартов HTTP **2.100725238 s**; максимальное число стартов в скользящем окне 60 s — **29**. AniList возвращал x-ratelimit-limit=30.
- HTTP 400, 429 и 5xx не наблюдались. Значит, backoff/retry HTTP-ошибок в этом реальном прогоне не потребовались; не заявляется их реальная проверка под принудительными ошибками AniList.
- 19 жанров, из них 18 с переводом миграции; 11032 связей. У 3 тайтлов mal_id=NULL — допустимое состояние.
- hasNextPage остаётся true на странице 80; остановка по --max-pages штатная. Redis **100→100**, что отдельно измерено до и после. Завершающий INFO worker показывает вычисленный max(updatedAt), а не сохранённый watermark; сохранение оценивается по Redis, не по этой строке лога.

## Locks/deadlocks/timeouts: границы доказательства

[CSV наблюдений](db-monitor.csv), [review серверного журнала](server-log-review.json), [числовая статистика](import-statistics.json).

В ходе импорта получены **669 выборок** pg_stat_activity/pg_locks, период 0.25 s (фактический максимальный разрыв 0.252 s). Зафиксированы:

- max lock_waiters=0, blockers=0, ungranted locks=0;
- deadlocks delta=0, conflicts delta=0;
- log_lock_waits=on, deadlock_timeout=100ms; в строках отдельной import-БД нет ERROR, long lock wait, deadlock, statement timeout или lock timeout;
- statement_timeout=0 и lock_timeout=0: ограничения в этой dev-БД отключены. HTTP timeout worker — 30 s; outer runner cap — 1200 s, не сработал.

Это отсутствие **наблюдаемых проблем** в данном одиночном прогоне. Sampling не исключает кратковременные waits между выборками; серверный журнал дополняет его для ожиданий дольше 100 ms. Max observed active query=0.368 ms — лишь максимум попавшего в выборки, не верхняя граница всех SQL-запросов. Конкурентный импорт/внешние блокирующие транзакции не моделировались.

## SQL-целостность и точная сверка source

[SQL](integrity_checks.sql), [вывод SQL](integrity-sql-pg16.txt), [скрипт точной сверки](check_integrity.py), [машинный результат](integrity.json).

Все 4000 captured Media ID уникальны и точно совпадают с набором anime.anilist_id в БД. Набор пар (anilist_id, genre.name_en) сравнен **целиком** по всем 80 страницам: 11032 ожидаемых = 11032 фактических, 0 missing/extra. Orphan links, duplicate links, duplicate anilist_id и invalid indexes — 0. После локальных rollback title_ru снова NULL у всех импортированных тайтлов. В саморевью дополнительно сверены все source-managed поля 4000 тайтлов и все 18 миграционных переводов жанров; synced_at как служебное время отдельно не сравнивается.

## Повторный upsert и частичные сбои — только локально

[local_checks.py](local_checks.py), [результаты](local-checks.json), [журнал](local-checks.log). Повторных HTTP-запросов к AniList нет. Используются сохранённые реальные media; изменения БД помещены во внешнюю транзакцию с create_savepoint и откатываются. Последовательности identity могут продвигаться даже при ROLLBACK — это нормальная семантика PostgreSQL, не дубликаты тайтлов.

Подтверждено:

1. Первая реальная страница (50 media) повторена дважды: число anime осталось 4000, внутренние ID совпали, жанровые snapshots совпали с source.
2. Перед replay заданы контрольные title_ru и genre.name_ru; повторный upsert их сохранил.
3. Для существующего тайтла genres=[] удаляет все связи; следующий snapshot=['Drama'] заменяет набор; соседний тайтл не меняется. mal_id корректно обновляется до NULL.
4. Реальный worker.run с локальным клиентом, реальной БД/Redis: обычный incremental останавливается на странице границы; сбой импорта второй страницы, ошибка fetch и max-pages сохраняют старый курсор. Контрольные cursor-значения в Redis восстановлены после тестов.

## Найденный пограничный риск: равная watermark секунда

**P2 / требуется решение команды.** [catalog_sync.py:291](../../backend/app/workers/catalog_sync.py#L291): после применения страницы `min(updatedAt) <= cursor` завершает проход и сохраняет максимум.

Условие риска: после предыдущего snapshot появились поздние изменения в той же односекундной корзине updatedAt, что старый watermark. Равные timestamp занимают несколько страниц. Такая гонка не была наблюдена в живом импорте; контролируемое воспроизведение проверяет защиту от неё, не утверждает её частоту в AniList.

Минимальный сценарий при старом cursor=100:

- страница 1: ID1 updatedAt=300, ID2 updatedAt=100 (позднее изменение);
- страница 2: ID3 updatedAt=100 (такое же позднее изменение);
- worker применяет ID1/ID2, останавливается на странице 1 и сохраняет cursor=300;
- ID3 не применён. Повторный incremental снова останавливается на странице 1 и не восстанавливает ID3.

Проверка с реальными imported DB-строками и реальным Redis показывает: контрольный title_en на первой странице применён, на следующей — нет. [local-checks.json](local-checks.json). Независимый минимальный [reproduce_cursor_boundary.py](reproduce_cursor_boundary.py) работает полностью без сети/БД/Redis и подтверждает два запуска: [JSON](cursor-boundary-reproduction.json), [лог](cursor-boundary-reproduction.log).

Рекомендация: согласовать overlap равной watermark секунды — продолжать до **строго более старой** страницы, а не <=, рассмотреть запас по времени и стабильный порядок при равных updatedAt. Добавить регрессии с большим числом равных timestamp на нескольких страницах и изменениями источника во время обхода. Это предложение исправляет описанный boundary-case, но само по себе не доказывает snapshot-consistency меняющегося offset API. Если команда полагается на гарантию невозможности поздних изменений с updatedAt<=watermark, её необходимо подтвердить отдельно; такой гарантии эта проверка не установила.

Backend самостоятельно не исправлялся; отдельный issue не создавался. Обычная граница, заданная тестом #22, проходит; FAIL относится к дополнительному no-loss сценарию равной секунды.

## Воспроизведение и ограничения

Использовать только новые отдельные PostgreSQL/Redis. Установить backend/requirements.txt в Python3.12, применить alembic upgrade head. DSN передавать через DATABASE_URL/REDIS_URL либо REVIEW_DATABASE_URL/REVIEW_REDIS_URL, не сохранять в repo. Runner требует пустой каталог anime и свежий Redis key, записывает исходные payload в SYNC_RAW_PAGES вне repo и запускает точный CLI. Повторный запуск требует нового изолированного окружения, а не очистки общего Redis.

Сначала run_import.py, затем local_checks.py и check_integrity.py (для app imports — PYTHONPATH=backend или запуск из backend). Для check_integrity.py нужен PG_LOG_PATH временного сервера. Независимый cursor-reproducer не требует сети. Саморевью проведено отдельно: [SELF_REVIEW.md](SELF_REVIEW.md). Добавлены расширенная source-сверка, защита raw payload от repo/перезаписи и [offline gate](verify_evidence.py) ([итог](verification.json)); gate сохраняет известный контролируемый FAIL. Секреты, сырые API payload, venv/бинарники/серверные журналы не входят в PR.

Временные PG16 и Redis после завершения проверок остановлены; данные PG и raw payload не удалялись.
