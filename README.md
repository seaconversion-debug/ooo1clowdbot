# SMM 2026 AI Content Engine

Реалізація проєкту за мотивами відео  
**"SMM 2026: AI-система масштабування контенту (повна стратегія)"**.

## Що робить цей проєкт

Це робочий MVP "AI Content Engine", який:

1. Берe **long-form** текст/транскрипт.
2. Дістає ключові меседжі.
3. Генерує контент-активи для 5+ платформ:
   - Instagram
   - TikTok
   - LinkedIn
   - X (Twitter)
   - Telegram
4. Будує календар публікацій.
5. Формує базову lead-funnel структуру (attract -> capture -> nurture -> convert).

## Структура

- `ai_content_engine/` - пакет з логікою генерації, CLI та експортом.
- `pipeline_profile.yaml` - візуальна/логічна схема MVP у конфігурації (доріжки, пакети, атрибуція).
- `examples/long_form_transcript.txt` - приклад вхідного long-form контенту.
- `workflows/n8n_smm_2026_template.json` - шаблон n8n workflow для автоматизації.
- `workflows/n8n_social_webhooks_template.json` - шаблон n8n webhook-ів для Instagram/TikTok/LinkedIn/X.
- `tests/` - базові unit-тести.

## Швидкий старт (CLI)

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --pipeline-profile pipeline_profile.yaml \
  --brand "My Agency" \
  --audience "SMB founders" \
  --tone "direct and strategic" \
  --lead-offer "AI content scaling checklist" \
  --output-dir output
```

Після запуску у папці `output/` з'являться:

- `content_plan.json`
- `assets.md`
- `content_packages.md`
- `asset_scores.csv`
- `calendar.csv`
- `lead_funnel.md`
- `lead_attribution.csv`
- `review_tasks.csv`

## Профіль пайплайну (вузли/доріжки/правила)

Файл `pipeline_profile.yaml` керує:

- distribution blueprint (платформа, формат, кількість варіантів, objective)
- контент-пакетами (`shorts`, `posts`, `carousels`, `email`)
- lead attribution правилами (`utm_campaign`, `crm_stage`, `email_stage`)

Через це можна швидко адаптувати MVP під іншу схему без переписування коду.

## Quick wins (1–4 тижні) — вже в MVP

Реалізовано:

1. **Profit scoring активів** — кожен asset має `predicted_profit_score`
2. **CTA-router за наміром** — `intent` + `cta_route` для кожного asset
3. **24h review tasks** — файл `review_tasks.csv` для пост-публікаційного циклу
4. **Activation filter** — можна активувати лише top-K або score-threshold активи
5. **DLQ root-cause tagging + auto-reanimation** — авто-класифікація причин падіння та bulk requeue
6. **24h review bot + auto Variant B** — слабкі активи автоматично отримують покращений варіант

CLI приклад:

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --pipeline-profile pipeline_profile.yaml \
  --top-k-assets 8 \
  --score-threshold 1.2 \
  --output-dir output
```

## Веб-інтерфейс (FastAPI)

Запуск:

```bash
python3 -m ai_content_engine.webapp --host 0.0.0.0 --port 8000
```

Далі відкрий у браузері:

- `http://localhost:8000/` - UI форма генерації.
- `http://localhost:8000/health` - healthcheck.
- `POST /api/generate` - JSON API.

## Клієнтський кабінет (пункт 2 для product-ready MVP)

Додано базовий "client cabinet", щоб проект можна було давати кінцевому клієнту, а не тільки адмінці:

- реєстрація: `GET/POST /app/register`
- логін: `GET/POST /app/login`
- dashboard: `GET /app/dashboard`
- logout: `GET /app/logout`
- створення проєкту: `POST /app/projects`
- workspace проєкту: `GET /app/projects/{project_id}`
- запуск генерації прямо з workspace: `POST /app/projects/{project_id}/generate`
- sales metrics input: `POST /app/projects/{project_id}/sales`
- roles management (owner): `POST /app/projects/{project_id}/members`
- onboarding wizard 1-2-3: `GET /app/onboarding`
- quick-start проект в onboarding: `POST /app/onboarding/create-starter`

Ролі доступу:

- `owner` — повний доступ, може призначати ролі
- `manager` — може запускати генерацію і вносити sales-метрики
- `read_only` — лише перегляд dashboard/workspace

Відкрий у браузері:

- `http://localhost:8000/app`

За замовчуванням дані кабінету зберігаються в SQLite:

- `output/client_portal.db`

Шлях можна змінити через `.env`:

```bash
CLIENT_PORTAL_DB=output/client_portal.db
```

Що є в dashboard/workspace:

- **Portfolio Sales Dashboard** (сумарні leads/sales/revenue/profit/ROI по доступних проєктах)
- **Project Sales Dashboard** (CTR, click->lead, lead->sale, CPL, CPA, ROAS, ROI)
- **One-project generation flow** (контент запускається в контексті конкретного клієнтського проєкту)
- **Onboarding 1-2-3** (create project -> first generation -> first sales metric, з прогресом)

### Monetization basics (plans & limits)

Додано базові тарифні плани, щоб MVP був готовий до комерціалізації:

- `starter` — до 3 проєктів, до 30 генерацій/місяць
- `pro` — до 15 проєктів, до 250 генерацій/місяць
- `agency` — до 100 проєктів, до 2000 генерацій/місяць

У dashboard є блок **Plan & limits** з:

- поточним планом
- лімітами (projects / monthly generation)
- кнопкою зміни плану (MVP billing simulation)

## Адмін-панель MVP

Після запуску webapp відкрий:

- `http://localhost:8000/admin` - адмін-панель черги публікації

Що є в адмінці:

- Dashboard статусів queue (`queued`, `processing`, `retry`, `success`, `failed`, `dead_letter`)
- Таблиця recent jobs
- Таблиця dead-letter jobs
- Кнопка `Process queue once` з live/dry-run параметрами
- Кнопка `Requeue` для кожного dead-letter job
- Root-cause breakdown для DLQ
- Bulk action: `Auto-reanimate recoverable dead letters`

### Захист адмін-панелі (token/basic auth)

За замовчуванням увімкнений `token` режим.  
Налаштуй у `.env`:

```bash
ADMIN_AUTH_MODE=token
ADMIN_AUTH_TOKEN=super-secret-token
```

Для API-запитів передавай:

```bash
X-Admin-Token: super-secret-token
```

Для браузера (token режим) відкривай:

```bash
http://localhost:8000/admin?admin_token=super-secret-token
```

Альтернатива — basic auth:

```bash
ADMIN_AUTH_MODE=basic
ADMIN_BASIC_USERNAME=admin
ADMIN_BASIC_PASSWORD=strong-password
```

Або `either` (приймає token або basic).

JSON API для адмінки:

- `GET /admin/api/state`
- `POST /admin/api/process-queue`
- `POST /admin/api/requeue-dead-letter/{dead_letter_id}`
- `POST /admin/api/requeue-dead-letter-bulk`
- `POST /admin/api/auto-reanimate`

## Режим з OpenAI

За замовчуванням працює **heuristic**-режим (без API-ключів).  
Щоб генерувати через OpenAI:

```bash
OPENAI_API_KEY=your_key_here python3 -m ai_content_engine.cli \
  --provider openai \
  --model gpt-4o-mini \
  --input examples/long_form_transcript.txt \
  --output-dir output
```

Опційно можна задати сумісний endpoint:

```bash
export OPENAI_BASE_URL="https://api.openai.com/v1/chat/completions"
```

## Автопублікація (Buffer / Telegram)

Є dry-run та live режими.

1) Скопіюй `.env.example` у `.env` та заповни ключі:

```bash
cp .env.example .env
```

2) Експортуй змінні (або підвантаж через shell):

```bash
set -a && source .env && set +a
```

3) Запускай CLI з publish-флагами:

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --publish-buffer \
  --publish-telegram
```

За замовчуванням це **dry-run** (без реальних API викликів).

Для live публікації додай:

```bash
--publish-live
```

У веб-формі це ті самі перемикачі в блоці **Auto publish**.

## Реальні конектори Instagram/TikTok/LinkedIn/X через n8n / Make

Для соцмереж додано orchestration-конектори через webhooks + чергу з ретраями.

### 1) Налаштуй webhooks

У `.env.example` вже є змінні для:

- generic:
  - `INSTAGRAM_WEBHOOK_URL`
  - `TIKTOK_WEBHOOK_URL`
  - `LINKEDIN_WEBHOOK_URL`
  - `X_WEBHOOK_URL`
- n8n:
  - `N8N_INSTAGRAM_WEBHOOK_URL`
  - `N8N_TIKTOK_WEBHOOK_URL`
  - `N8N_LINKEDIN_WEBHOOK_URL`
  - `N8N_X_WEBHOOK_URL`
- Make:
  - `MAKE_INSTAGRAM_WEBHOOK_URL`
  - `MAKE_TIKTOK_WEBHOOK_URL`
  - `MAKE_LINKEDIN_WEBHOOK_URL`
  - `MAKE_X_WEBHOOK_URL`

Опційно:

- `SOCIAL_WEBHOOK_BEARER_TOKEN` або платформні токени (`INSTAGRAM_WEBHOOK_BEARER_TOKEN` тощо)
- `SOCIAL_WEBHOOK_TIMEOUT_SECONDS`
- `SOCIAL_WEBHOOK_HEADER_NAME` / `SOCIAL_WEBHOOK_HEADER_VALUE`

### 2) Постав jobs у queue

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --queue-platforms instagram,tiktok,linkedin,x \
  --queue-db output/publish_queue.db \
  --queue-log output/publish_queue.log \
  --queue-max-attempts 5
```

### 3) Оброби queue worker-ом (разово)

```bash
python3 -m ai_content_engine.queue_worker \
  --platforms instagram,tiktok,linkedin,x \
  --provider auto \
  --queue-db output/publish_queue.db \
  --queue-log output/publish_queue.log \
  --limit 50 \
  --batch-size 20 \
  --rate-limit-per-second 2 \
  --retry-base-seconds 5 \
  --retry-max-seconds 300
```

За замовчуванням worker працює в **dry-run** режимі.
Для реальних webhook викликів додай:

```bash
--live
```

### 4) One-shot режим (enqueue + process once)

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --queue-platforms instagram,tiktok,linkedin,x \
  --orchestration-provider n8n \
  --queue-process-once \
  --queue-batch-size 20 \
  --queue-rate-limit-per-second 2 \
  --publish-live
```

### Як працюють idempotency, DLQ, batching, rate-limit

- Queue: SQLite (`output/publish_queue.db`)
- Логи: file logger (`output/publish_queue.log`)
- Idempotency key: SHA-256 від `(platform + payload)`; дублікати не ставляться повторно.
- Dead-letter queue: таблиця `dead_letter_jobs` для задач, що вичерпали `max_attempts`.
- Retry policy: exponential backoff (`base * 2^(attempt-1)`, з upper cap)
- Статуси jobs: `queued`, `processing`, `retry`, `success`, `failed`
- Batch processing: обробка порціями (`--batch-size` / `--queue-batch-size`)
- Rate-limit control (prod/live): `--rate-limit-per-second` / `--queue-rate-limit-per-second`

## 24h Review Bot + Auto Variant B

Механіка:

1. Береться `content_plan.json` + файл метрик (`csv/json/jsonl`)
2. Для due review задач оцінюється перформанс (leads / engagement / ctr)
3. Якщо актив слабкий — автоматично генерується `Variant B`
4. Опційно `Variant B` одразу ставиться в publish queue

Запуск:

```bash
python3 -m ai_content_engine.review_worker \
  --content-plan output/content_plan.json \
  --metrics examples/metrics.csv \
  --output-dir output/review_bot \
  --auto-enqueue-variant-b \
  --queue-db output/publish_queue.db \
  --queue-platforms instagram,tiktok,linkedin,x
```

> Якщо `--queue-platforms` не задано, worker автоматично візьме тільки підтримувані social-платформи (`instagram,tiktok,linkedin,x`) і пропустить інші (наприклад `telegram`) без падіння.

Результати:

- `review_report.json`
- `variant_assets.json`
- `variant_assets.csv`
- `content_plan_with_variants.json`

## Тести

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## One-click smoke test (для нетехнічного запуску)

Якщо хочеш швидко перевірити весь MVP одним запуском:

```bash
bash scripts/smoke_mvp.sh
```

Що робить скрипт автоматично:

1. Підіймає `.venv` і встановлює залежності
2. Проганяє unit-тести
3. Генерує контент-план
4. Перевіряє queue + process-once
5. Запускає 24h review bot + auto Variant B
6. Коротко піднімає webapp і перевіряє `/health` та `/admin`

Результати складаються в:

- `output/smoke_mvp/demo`
- `output/smoke_mvp/queue`
- `output/smoke_mvp/review_bot`
- `output/smoke_mvp/webapp.log`

## Як це мапиться на стратегію з відео

- **Long-form як основа** -> один вхідний транскрипт.
- **AI Content Engine** -> генерація key messages + assets.
- **Репакування контенту** -> формати під різні платформи.
- **Масштабування 5+ каналів** -> мультиплатформний пайплайн.
- **Контент у ліди** -> CTA + lead funnel.