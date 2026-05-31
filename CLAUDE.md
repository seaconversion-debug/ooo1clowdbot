# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**SMM 2026 AI Content Engine** — CLI-инструмент для конвертации long-form контента (транскрипты, видео) в структурированный контент-план для 5+ платформ (Instagram, TikTok, LinkedIn, X, Telegram).

Проект без внешних зависимостей — только Python stdlib (≥ 3.10).

## Commands

```bash
# Запуск (heuristic-режим, без API-ключей)
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --brand "Brand Name" \
  --audience "SMBs and creators" \
  --tone "direct and strategic" \
  --lead-offer "AI Content checklist"

# Запуск с OpenAI
OPENAI_API_KEY=sk-... python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --provider openai \
  --model gpt-4o-mini

# Тесты
python3 -m unittest discover -s tests -p "test_*.py"

# Линтинг (ruff, если установлен)
ruff check ai_content_engine/

# Сборка пакета
pip install -e .
```

## Architecture

Четыре модуля с однонаправленной зависимостью: `cli → engine → models`, `cli → io → models`.

| Модуль | Роль |
|---|---|
| `models.py` | Pydantic-style dataclasses: `CreatorContext`, `ContentAsset`, `CalendarItem`, `LeadFunnelStep`, `ContentEngineResult` |
| `engine.py` | Два движка: `HeuristicContentEngine` (правила) и `OpenAIContentEngine` (API, наследует heuristic) |
| `io.py` | `write_outputs()` — генерирует 4 файла в output-директорию |
| `cli.py` | Парсинг аргументов, сборка `CreatorContext`, запуск движка, вызов `write_outputs()` |

### Двухрежимный движок

**HeuristicContentEngine** — полностью детерминированный pipeline из 5 шагов:
1. Извлечение key messages (скоринг предложений по ключевым словам из `SCORE_KEYWORDS`)
2. Сборка summary
3. Генерация 17 ассетов по `PLATFORM_BLUEPRINT` (циклический обход ключевых сообщений и hook-шаблонов)
4. Создание календаря публикаций (`date = today + (asset_index % days)`)
5. Статическая 4-этапная воронка (attract → capture → nurture → convert)

**OpenAIContentEngine** переопределяет `generate()`: отправляет запрос к API, получает JSON, заполняет пустые поля через fallback на heuristic-движок. Использует `urllib.request` (без httpx/requests). Переменные среды: `OPENAI_API_KEY`, `OPENAI_BASE_URL`.

### Структура вывода

```
output/
├── content_plan.json   # полный результат в JSON
├── assets.md           # human-readable ассеты с body-copy
├── calendar.csv        # расписание публикаций
└── lead_funnel.md      # воронка по этапам
```

### n8n интеграция

`workflows/n8n_smm_2026_template.json` — готовый шаблон n8n для оркестрации: Manual trigger → OpenAI → Buffer (соцсети) + Telegram. Параметры: `OPENAI_API_KEY`, `BUFFER_PROFILE_ID`, `TELEGRAM_CHAT_ID`.

## Key Conventions

- **Нет внешних зависимостей** — не добавлять сторонние библиотеки без веской причины.
- **Fallback-логика** — OpenAI-движок всегда должен уметь откатиться на heuristic при ошибке API.
- **`PLATFORM_BLUEPRINT`** в `engine.py` — единственный источник истины о том, сколько ассетов создаётся для каждой платформы/формата.
- Тесты используют `unittest` из stdlib — не переходить на pytest без явной необходимости.
- Выходная директория `output/` игнорируется в `.gitignore` — не коммитить сгенерированные файлы.
