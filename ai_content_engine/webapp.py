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
from .publish_queue import PublishQueue, configure_queue_logger, process_queue_once
from .publishers import build_publisher_from_env
from .social_orchestration import build_social_connectors_from_env, parse_platforms

app = FastAPI(title="SMM 2026 AI Content Engine", version="0.3.0")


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
      Генерація мультиплатформного контент-плану з long-form тексту + опціональний автопостинг та social queue.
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

      <div class="grid">
        <div>
          <label>Pipeline profile path</label>
          <input type="text" name="pipeline_profile" value="pipeline_profile.yaml" />
        </div>
        <div></div>
      </div>

      <fieldset>
        <legend>Auto publish (direct)</legend>
        <label><input type="checkbox" name="publish_buffer" /> Buffer</label>
        <label><input type="checkbox" name="publish_telegram" /> Telegram</label>
        <label><input type="checkbox" name="publish_live" /> Live mode (by default dry-run)</label>
      </fieldset>

      <fieldset>
        <legend>Social queue via n8n / Make webhooks</legend>
        <div class="grid">
          <div>
            <label>Queue platforms (comma-separated)</label>
            <input type="text" name="queue_platforms" value="" placeholder="instagram,tiktok,linkedin,x" />
          </div>
          <div>
            <label>Orchestration provider</label>
            <select name="orchestration_provider">
              <option value="auto">auto</option>
              <option value="n8n">n8n</option>
              <option value="make">make</option>
              <option value="generic">generic</option>
            </select>
          </div>
        </div>

        <div class="grid">
          <div>
            <label>Queue DB path</label>
            <input type="text" name="queue_db" value="output/publish_queue.db" />
          </div>
          <div>
            <label>Queue log path</label>
            <input type="text" name="queue_log" value="output/publish_queue.log" />
          </div>
        </div>

        <div class="grid">
          <div>
            <label>Max attempts</label>
            <input type="number" name="queue_max_attempts" min="1" value="5" />
          </div>
          <div>
            <label>Process limit</label>
            <input type="number" name="queue_limit" min="1" value="50" />
          </div>
        </div>

        <div class="grid">
          <div>
            <label>Batch size</label>
            <input type="number" name="queue_batch_size" min="1" value="20" />
          </div>
          <div>
            <label>Rate limit (req/sec, 0 to disable)</label>
            <input type="number" name="queue_rate_limit_per_second" min="0" step="0.1" value="0" />
          </div>
        </div>

        <div class="grid">
          <div>
            <label>Retry base (seconds)</label>
            <input type="number" name="queue_retry_base_seconds" min="0" value="5" />
          </div>
          <div>
            <label>Retry max (seconds)</label>
            <input type="number" name="queue_retry_max_seconds" min="0" value="300" />
          </div>
        </div>

        <label><input type="checkbox" name="queue_process_once" /> Process queue once now</label>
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
    pipeline_profile: str = "pipeline_profile.yaml"
    publish_buffer: bool = False
    publish_telegram: bool = False
    publish_live: bool = False
    queue_platforms: str = ""
    queue_db: str = "output/publish_queue.db"
    queue_log: str = "output/publish_queue.log"
    queue_max_attempts: int = Field(default=5, ge=1)
    queue_limit: int = Field(default=50, ge=1)
    queue_batch_size: int = Field(default=20, ge=1)
    queue_rate_limit_per_second: float = Field(default=0.0, ge=0)
    queue_retry_base_seconds: int = Field(default=5, ge=0)
    queue_retry_max_seconds: int = Field(default=300, ge=0)
    queue_process_once: bool = False
    orchestration_provider: Literal["auto", "n8n", "make", "generic"] = "auto"


def _run_generation(payload: GeneratePayload) -> dict:
    context = CreatorContext(
        brand=payload.brand,
        audience=payload.audience,
        tone=payload.tone,
        lead_offer=payload.lead_offer,
    )
    engine = build_engine(payload.provider, payload.model)
    result = engine.generate(
        transcript=payload.transcript,
        context=context,
        days=payload.days,
        pipeline_profile_path=payload.pipeline_profile,
    )

    run_id = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
    output_dir = Path(payload.output_dir) / run_id
    paths = write_outputs(result=result, output_dir=output_dir)

    publish_data = None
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

    queue_report = None
    if payload.queue_platforms.strip():
        queue_platforms = parse_platforms(payload.queue_platforms)
        queue = PublishQueue(Path(payload.queue_db))
        enqueue_report = queue.enqueue_assets_report(
            assets=result.assets,
            target_platforms=queue_platforms,
            max_attempts=payload.queue_max_attempts,
        )

        queue_report = {
            "platforms": queue_platforms,
            "enqueued_created": enqueue_report.created,
            "enqueued_duplicate": enqueue_report.duplicate,
            "enqueued_total": enqueue_report.total,
            "stats_before_process": queue.stats(),
            "db_path": payload.queue_db,
            "log_path": payload.queue_log,
        }

        if payload.queue_process_once:
            connectors, warnings = build_social_connectors_from_env(
                queue_platforms,
                provider=payload.orchestration_provider,
            )
            logger = configure_queue_logger(Path(payload.queue_log))
            summary = process_queue_once(
                queue=queue,
                connectors=connectors,
                dry_run=not payload.publish_live,
                limit=payload.queue_limit,
                batch_size=payload.queue_batch_size,
                rate_limit_per_second=payload.queue_rate_limit_per_second,
                retry_base_seconds=payload.queue_retry_base_seconds,
                retry_max_seconds=payload.queue_retry_max_seconds,
                logger=logger,
            )
            queue_report["process_summary"] = summary
            queue_report["warnings"] = warnings
            queue_report["stats_after_process"] = queue.stats()

    return {
        "summary": result.summary,
        "key_messages": result.key_messages,
        "assets_count": len(result.assets),
        "content_package_count": len(result.content_packages),
        "lead_attribution_events_count": len(result.lead_attribution_events),
        "calendar_items": len(result.calendar),
        "pipeline_profile_source": result.pipeline_profile.get("source", "unknown"),
        "output_paths": {name: str(path) for name, path in paths.items()},
        "publish_report": publish_data,
        "queue_report": queue_report,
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

    queue_section = ""
    if report.get("queue_report") is not None:
        queue = report["queue_report"]
        warnings_html = "".join(f"<li>{html.escape(item)}</li>" for item in queue.get("warnings", []))
        queue_section = (
            "<h2>Queue report</h2>"
            f"<p>Platforms: {html.escape(', '.join(queue.get('platforms', [])))}</p>"
            f"<p>Enqueued jobs: <b>created={queue.get('enqueued_created', 0)} "
            f"duplicate={queue.get('enqueued_duplicate', 0)} total={queue.get('enqueued_total', 0)}</b></p>"
            f"<p>DB: <code>{html.escape(queue.get('db_path', ''))}</code></p>"
            f"<p>Log: <code>{html.escape(queue.get('log_path', ''))}</code></p>"
            f"<p>Stats before: <code>{html.escape(str(queue.get('stats_before_process', {})))}</code></p>"
            f"<p>Process summary: <code>{html.escape(str(queue.get('process_summary', {})))}</code></p>"
            f"<p>Stats after: <code>{html.escape(str(queue.get('stats_after_process', {})))}</code></p>"
            f"<ul>{warnings_html}</ul>"
        )

    return f"""
<!doctype html>
<html>
  <head><meta charset="utf-8" /><title>Generation Result</title></head>
  <body style="font-family: Arial, sans-serif; margin: 24px; max-width: 980px;">
    <h1>Generation completed</h1>
    <p><b>Summary:</b> {html.escape(report["summary"])}</p>
    <p><b>Assets:</b> {report["assets_count"]} | <b>Packages:</b> {report.get("content_package_count", 0)} | <b>Attribution events:</b> {report.get("lead_attribution_events_count", 0)} | <b>Calendar items:</b> {report["calendar_items"]}</p>
    <p><b>Pipeline profile:</b> <code>{html.escape(str(report.get("pipeline_profile_source", "unknown")))}</code></p>
    <h2>Key messages</h2>
    <ul>{key_messages_html}</ul>
    <h2>Output files</h2>
    <ul>{paths_html}</ul>
    {publish_section}
    {queue_section}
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
    try:
        return JSONResponse(_run_generation(payload))
    except (ValueError, RuntimeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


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
    pipeline_profile: str = Form("pipeline_profile.yaml"),
    publish_buffer: str | None = Form(default=None),
    publish_telegram: str | None = Form(default=None),
    publish_live: str | None = Form(default=None),
    queue_platforms: str = Form(""),
    queue_db: str = Form("output/publish_queue.db"),
    queue_log: str = Form("output/publish_queue.log"),
    queue_max_attempts: int = Form(5),
    queue_limit: int = Form(50),
    queue_batch_size: int = Form(20),
    queue_rate_limit_per_second: float = Form(0),
    queue_retry_base_seconds: int = Form(5),
    queue_retry_max_seconds: int = Form(300),
    queue_process_once: str | None = Form(default=None),
    orchestration_provider: str = Form("auto"),
) -> HTMLResponse:
    provider_value = orchestration_provider if orchestration_provider in ("auto", "n8n", "make", "generic") else "auto"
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
        pipeline_profile=pipeline_profile,
        publish_buffer=publish_buffer is not None,
        publish_telegram=publish_telegram is not None,
        publish_live=publish_live is not None,
        queue_platforms=queue_platforms,
        queue_db=queue_db,
        queue_log=queue_log,
        queue_max_attempts=queue_max_attempts,
        queue_limit=queue_limit,
        queue_batch_size=queue_batch_size,
        queue_rate_limit_per_second=queue_rate_limit_per_second,
        queue_retry_base_seconds=queue_retry_base_seconds,
        queue_retry_max_seconds=queue_retry_max_seconds,
        queue_process_once=queue_process_once is not None,
        orchestration_provider=provider_value,
    )
    try:
        report = _run_generation(payload)
    except (ValueError, RuntimeError) as exc:
        return HTMLResponse(
            f"<html><body><h2>Error</h2><p>{html.escape(str(exc))}</p><p><a href='/'>Back</a></p></body></html>",
            status_code=400,
        )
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
