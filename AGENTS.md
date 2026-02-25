# AGENTS.md

## Cursor Cloud specific instructions

This is a zero-dependency Python CLI project (Python >= 3.10). No databases, Docker, or external services needed for default (heuristic) mode.

### Key commands

| Task | Command |
|---|---|
| Install (dev) | `pip install -e .` |
| Lint | `python3 -m pyflakes ai_content_engine/ tests/` |
| Tests | `python3 -m unittest discover -s tests -p "test_*.py"` |
| Run CLI | `python3 -m ai_content_engine.cli --input examples/long_form_transcript.txt --output-dir output` |

See `README.md` for full CLI flags (`--brand`, `--audience`, `--tone`, `--lead-offer`, `--provider openai`).

### Notes

- The heuristic provider (default) requires no API keys. OpenAI provider requires `OPENAI_API_KEY` env var.
- Output files are generated in the `--output-dir` directory: `content_plan.json`, `assets.md`, `calendar.csv`, `lead_funnel.md`.
- The `output/` directory is gitignored.
