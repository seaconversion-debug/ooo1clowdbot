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
- `examples/long_form_transcript.txt` - приклад вхідного long-form контенту.
- `workflows/n8n_smm_2026_template.json` - шаблон n8n workflow для автоматизації.
- `tests/` - базові unit-тести.

## Швидкий старт (CLI)

```bash
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --brand "My Agency" \
  --audience "SMB founders" \
  --tone "direct and strategic" \
  --lead-offer "AI content scaling checklist" \
  --output-dir output
```

Після запуску у папці `output/` з'являться:

- `content_plan.json`
- `assets.md`
- `calendar.csv`
- `lead_funnel.md`

## Веб-інтерфейс (FastAPI)

Запуск:

```bash
python3 -m ai_content_engine.webapp --host 0.0.0.0 --port 8000
```

Далі відкрий у браузері:

- `http://localhost:8000/` - UI форма генерації.
- `http://localhost:8000/health` - healthcheck.
- `POST /api/generate` - JSON API.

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

## Тести

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## Як це мапиться на стратегію з відео

- **Long-form як основа** -> один вхідний транскрипт.
- **AI Content Engine** -> генерація key messages + assets.
- **Репакування контенту** -> формати під різні платформи.
- **Масштабування 5+ каналів** -> мультиплатформний пайплайн.
- **Контент у ліди** -> CTA + lead funnel.