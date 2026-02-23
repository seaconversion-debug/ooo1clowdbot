# Cursor Handoff (Browser -> Laptop)

Останнє оновлення: 2026-02-22

## 1) Що це за проєкт

Це MVP **SMM 2026 AI Content Engine**:

- генерує контент-план з long-form транскрипту;
- формує активи для Instagram/TikTok/LinkedIn/X/Telegram;
- має queue + retry + idempotency + dead-letter queue;
- має web UI і admin panel з auth;
- має quick wins (scoring, CTA routing, 24h review tasks);
- має **24h review bot + auto Variant B**;
- має one-click smoke script для перевірки всього потоку.

---

## 2) Поточна гілка і останні коміти

Працювали на гілці:

- `cursor/-bc-8e485359-53af-4b18-a0e2-53f2f224199a-f65e`

Ключові останні коміти:

1. `ce880ee` - Make smoke script robust without python3-venv
2. `856a341` - Add one-click MVP smoke test script
3. `28b0766` - Filter unsupported platforms during variant auto-enqueue
4. `4e62078` - Add 24h review bot with auto Variant B and reanimate API
5. `5f4ee3e` - Add DLQ root-cause tagging and auto-reanimation workflows
6. `9a95ff4` - Implement quick wins: asset scoring, CTA routing, and 24h review tasks
7. `5ff5032` - Protect admin panel with token/basic authentication
8. `7863184` - Add admin panel for queue operations and dead-letter recovery

---

## 3) Що саме додано в останніх ітераціях

### Review bot / Variant B

- `ai_content_engine/review_bot.py`
- `ai_content_engine/review_worker.py`
- новий script entrypoint в `pyproject.toml`:
  - `ai-content-engine-review-worker`
- новий приклад метрик:
  - `examples/metrics.csv`

### Admin API

- `POST /admin/api/auto-reanimate` у `ai_content_engine/webapp.py`

### One-click тестування

- `scripts/smoke_mvp.sh` (автоматичний smoke test)
- README оновлено з інструкцією запуску

---

## 4) Як запустити повну перевірку (1 команда)

```bash
cd /workspace
bash scripts/smoke_mvp.sh
```

Скрипт перевіряє:

1. unit tests
2. генерацію контенту
3. queue + process-once
4. review bot + variant B
5. webapp `/health` + `/admin`

Результати:

- `output/smoke_mvp/demo`
- `output/smoke_mvp/queue`
- `output/smoke_mvp/review_bot`
- `output/smoke_mvp/webapp.log`

---

## 5) Що робити на ноутбуці (щоб продовжити)

1. Відкрити той самий репозиторій в Cursor.
2. Перейти на гілку:
   - `cursor/-bc-8e485359-53af-4b18-a0e2-53f2f224199a-f65e`
3. Зробити pull.
4. Відкрити цей файл `CURSOR_HANDOFF.md`.
5. Запустити:
   - `bash scripts/smoke_mvp.sh`

---

## 6) Підказка-промпт для нового чату в Cursor (скопіюй)

```text
Продовжуй розробку цього MVP.
Спочатку прочитай файл CURSOR_HANDOFF.md і README.md.
Потім:
1) перевір, що smoke тест проходить (bash scripts/smoke_mvp.sh),
2) запропонуй наступні 3 кроки для росту прибутку,
3) реалізуй крок №1 end-to-end з тестами, комітом і пушем.
```

---

## 7) Де лежить повний технічний transcript цієї cloud-сесії

У cloud-середовищі файл transcript:

- `/home/ubuntu/.cursor/projects/workspace/agent-transcripts/bc-8e485359-53af-4b18-a0e2-53f2f224199a.txt`

Якщо потрібно, його можна додатково експортувати окремо.
