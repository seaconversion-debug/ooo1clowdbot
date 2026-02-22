from __future__ import annotations

import argparse
import datetime as dt
import html
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .io import write_outputs
from .models import CreatorContext
from .providers import build_engine
from .publishers import build_publisher_from_env

app = FastAPI(title="SMM 2026 AI Content Engine", version="0.2.0")


HOME_HTML = """
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>SMM 2026 AI Content Engine</title>
    <style>
      body { font-family: Arial, sans-serif; margin: 24px; max-width: 980px; }
      textarea { width: 100%; min-height: 220px; }
      input[type="text"], input[type="number"], select { width: 100%; padding: 6px; margin: 4px 0 12px; }
      .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
      .actions { margin-top: 16px; }
      .muted { color: #666; }
      code { background: #f5f5f5; padding: 2px 4px; }
    </style>
  </head>
  <body>
    <h1>SMM 2026 AI Content Engine</h1>
    <p class="muted">
      Генерація мультиплатформного контент-плану з long-form тексту + опціональний автопостинг у Buffer/Telegram.
    </p>
    <form method="post" action="/generate">
      <label>Transcript / long-form текст</label>
      <textarea name="transcript" placeholder="Вставте транскрипт або довгий текст..." required></textarea>

      <div class="grid">
        <div>
          <label>Provider</label>
          <select name="provider">
            <option value="heuristic">heuristic</option>
            <option value="openai">openai</option>
          </select>
        </div>
        <div>
          <label>Model</label>
          <input type="text" name="model" value="gpt-4o-mini" />
        </div>
      </div>

      <div class="grid">
        <div>
          <label>Brand</label>
          <input type="text" name="brand" value="Your Brand" />
        </div>
        <div>
          <label>Audience</label>
          <input type="text" name="audience" value="SMBs and creators" />
        </div>
      </div>

      <div class="grid">
        <div>
          <label>Tone</label>
          <input type="text" name="tone" value="direct and strategic" />
        </div>
        <div>
          <label>Lead offer</label>
          <input type="text" name="lead_offer" value="AI Content Engine checklist" />
        </div>
      </div>

      <div class="grid">
        <div>
          <label>Publishing window (days)</label>
          <input type="number" name="days" min="1" value="14" />
        </div>
        <div>
          <label>Output directory</label>
          <input type="text" name="output_dir" value="output/web" />
        </div>
      </div>

      <fieldset>
        <legend>Auto publish</legend>
        <label><input type="checkbox" name="publish_buffer" /> Buffer</label>
        <label><input type="checkbox" name="publish_telegram" /> Telegram</label>
        <label><input type="checkbox" name="publish_live" /> Live mode (by default dry-run)</label>
      </fieldset>

      <div class="actions">
        <button type="submit">Generate</button>
      </div>
    </form>
  </body>
</html>
"""


class GeneratePayload(BaseModel):
    transcript: str = Field(min_length=1)
    provider: Literal["heuristic", "openai"] = "heuristic"
    model: str = "gpt-4o-mini"
    days: int = Field(default=14, ge=1)
    brand: str = "Your Brand"
    audience: str = "SMBs and creators"
    tone: str = "direct and strategic"
    lead_offer: str = "AI Content Engine checklist"
    output_dir: str = "output/web"
    publish_buffer: bool = False
    publish_telegram: bool = False
    publish_live: bool = False


def _run_generation(payload: GeneratePayload) -> dict:
    context = CreatorContext(
        brand=payload.brand,
        audience=payload.audience,
        tone=payload.tone,
        lead_offer=payload.lead_offer,
    )
    engine = build_engine(payload.provider, payload.model)
    result = engine.generate(transcript=payload.transcript, context=context, days=payload.days)

    run_id = dt.datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    output_dir = Path(payload.output_dir) / run_id
    paths = write_outputs(result=result, output_dir=output_dir)

    publish_data = None
    warnings: list[str] = []
    if payload.publish_buffer or payload.publish_telegram:
        publisher, warnings = build_publisher_from_env(
            use_buffer=payload.publish_buffer,
            use_telegram=payload.publish_telegram,
            dry_run=not payload.publish_live,
        )
        if publisher is not None:
            report = publisher.publish_assets(result.assets)
            report.warnings.extend(warnings)
            publish_data = report.to_dict()
        elif warnings:
            publish_data = {"dry_run": not payload.publish_live, "events": [], "warnings": warnings}

    return {
        "summary": result.summary,
        "key_messages": result.key_messages,
        "assets_count": len(result.assets),
        "calendar_items": len(result.calendar),
        "output_paths": {name: str(path) for name, path in paths.items()},
        "publish_report": publish_data,
        "metadata": result.metadata,
    }


def _render_result_html(report: dict) -> str:
    key_messages_html = "".join(f"<li>{html.escape(item)}</li>" for item in report["key_messages"][:8])
    paths_html = "".join(
        f"<li><b>{html.escape(name)}</b>: <code>{html.escape(path)}</code></li>"
        for name, path in report["output_paths"].items()
    )
    publish_section = ""
    if report.get("publish_report") is not None:
        publish = report["publish_report"]
        warnings = "".join(f"<li>{html.escape(item)}</li>" for item in publish.get("warnings", []))
        events = "".join(
            "<li>"
            f"{html.escape(event['channel'])} | {html.escape(event['asset_id'])} | "
            f"{'OK' if event['ok'] else 'ERROR'} | {html.escape(event['message'])}"
            "</li>"
            for event in publish.get("events", [])
        )
        publish_section = (
            "<h2>Publish report</h2>"
            f"<p>Dry run: <b>{publish.get('dry_run', True)}</b></p>"
            f"<ul>{warnings}</ul>"
            f"<ul>{events}</ul>"
        )

    return f"""
<!doctype html>
<html>
  <head><meta charset="utf-8" /><title>Generation Result</title></head>
  <body style="font-family: Arial, sans-serif; margin: 24px; max-width: 980px;">
    <h1>Generation completed</h1>
    <p><b>Summary:</b> {html.escape(report["summary"])}</p>
    <p><b>Assets:</b> {report["assets_count"]} | <b>Calendar items:</b> {report["calendar_items"]}</p>
    <h2>Key messages</h2>
    <ul>{key_messages_html}</ul>
    <h2>Output files</h2>
    <ul>{paths_html}</ul>
    {publish_section}
    <p><a href="/">Back</a></p>
  </body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return HOME_HTML


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/generate")
def generate_api(payload: GeneratePayload) -> JSONResponse:
    return JSONResponse(_run_generation(payload))


@app.post("/generate", response_class=HTMLResponse)
def generate_form(
    transcript: str = Form(...),
    provider: str = Form("heuristic"),
    model: str = Form("gpt-4o-mini"),
    days: int = Form(14),
    brand: str = Form("Your Brand"),
    audience: str = Form("SMBs and creators"),
    tone: str = Form("direct and strategic"),
    lead_offer: str = Form("AI Content Engine checklist"),
    output_dir: str = Form("output/web"),
    publish_buffer: str | None = Form(default=None),
    publish_telegram: str | None = Form(default=None),
    publish_live: str | None = Form(default=None),
) -> HTMLResponse:
    payload = GeneratePayload(
        transcript=transcript,
        provider=provider,
        model=model,
        days=days,
        brand=brand,
        audience=audience,
        tone=tone,
        lead_offer=lead_offer,
        output_dir=output_dir,
        publish_buffer=publish_buffer is not None,
        publish_telegram=publish_telegram is not None,
        publish_live=publish_live is not None,
    )
    report = _run_generation(payload)
    return HTMLResponse(_render_result_html(report))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run web UI for AI Content Engine.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    uvicorn.run("ai_content_engine.webapp:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
