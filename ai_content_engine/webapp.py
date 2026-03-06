from __future__ import annotations

import argparse
import datetime as dt
import html
import os
from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, Form, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .admin_auth import require_admin_auth
from .client_portal import (
    DEFAULT_CLIENT_PORTAL_DB,
    PLAN_CATALOG,
    ClientPortalStore,
    can_write_project,
    resolve_client_portal_db_path,
)
from .io import write_outputs
from .models import CreatorContext
from .providers import build_engine
from .publish_queue import PublishQueue, configure_queue_logger, process_queue_once
from .publishers import build_publisher_from_env
from .social_orchestration import build_social_connectors_from_env, parse_platforms

app = FastAPI(title="SMM 2026 AI Content Engine", version="0.3.0")

ADMIN_DEFAULT_QUEUE_DB = "output/publish_queue.db"
ADMIN_DEFAULT_QUEUE_LOG = "output/publish_queue.log"
ADMIN_DEFAULT_PLATFORMS = "instagram,tiktok,linkedin,x"
CLIENT_SESSION_COOKIE = "client_session_token"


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
    <p>
      <a href="/app">Open client cabinet</a> |
      <a href="/admin">Admin panel</a>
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
        <legend>Quick wins controls</legend>
        <div class="grid">
          <div>
            <label>Top-K assets to activate (0 = all)</label>
            <input type="number" min="0" name="top_k_assets" value="0" />
          </div>
          <div>
            <label>Score threshold (predicted profit)</label>
            <input type="number" min="0" step="0.1" name="score_threshold" value="0" />
          </div>
        </div>
      </fieldset>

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
    top_k_assets: int = Field(default=0, ge=0)
    score_threshold: float = Field(default=0.0, ge=0)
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


class AdminProcessPayload(BaseModel):
    queue_db: str = ADMIN_DEFAULT_QUEUE_DB
    queue_log: str = ADMIN_DEFAULT_QUEUE_LOG
    platforms: str = ADMIN_DEFAULT_PLATFORMS
    provider: Literal["auto", "n8n", "make", "generic"] = "auto"
    live: bool = False
    limit: int = Field(default=50, ge=1)
    batch_size: int = Field(default=20, ge=1)
    rate_limit_per_second: float = Field(default=0.0, ge=0)
    retry_base_seconds: int = Field(default=5, ge=0)
    retry_max_seconds: int = Field(default=300, ge=0)


class AdminRequeuePayload(BaseModel):
    queue_db: str = ADMIN_DEFAULT_QUEUE_DB


class AdminBulkRequeuePayload(BaseModel):
    queue_db: str = ADMIN_DEFAULT_QUEUE_DB
    limit: int = Field(default=50, ge=1)
    root_cause: str = ""
    only_recoverable: bool = False


class AdminAutoReanimatePayload(BaseModel):
    queue_db: str = ADMIN_DEFAULT_QUEUE_DB
    limit: int = Field(default=100, ge=1)


def _serialize_admin_job(job) -> dict[str, Any]:  # noqa: ANN001
    payload = job.payload if isinstance(job.payload, dict) else {}
    return {
        "id": job.id,
        "platform": job.platform,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "next_attempt_at": job.next_attempt_at,
        "updated_at": job.updated_at,
        "last_error": job.last_error,
        "asset_id": payload.get("asset_id", ""),
        "target_platform": payload.get("target_platform", ""),
        "idempotency_key": job.idempotency_key,
    }


def _serialize_dead_letter(job) -> dict[str, Any]:  # noqa: ANN001
    payload = job.payload if isinstance(job.payload, dict) else {}
    return {
        "id": job.id,
        "original_job_id": job.original_job_id,
        "platform": job.platform,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "failed_at": job.failed_at,
        "last_error": job.last_error,
        "asset_id": payload.get("asset_id", ""),
        "idempotency_key": job.idempotency_key,
        "root_cause": job.root_cause,
        "recommended_action": job.recommended_action,
        "is_recoverable": job.is_recoverable,
    }


def _select_active_assets(assets, *, top_k_assets: int, score_threshold: float):  # noqa: ANN001
    filtered = [asset for asset in assets if asset.predicted_profit_score >= score_threshold]
    ranked = sorted(filtered, key=lambda asset: asset.predicted_profit_score, reverse=True)
    if top_k_assets > 0:
        ranked = ranked[:top_k_assets]
    return ranked


def _admin_state(
    *,
    queue_db: str,
    jobs_limit: int = 50,
    dead_limit: int = 50,
    status_filter: str = "",
    dead_root_cause: str = "",
    dead_only_recoverable: bool = False,
) -> dict[str, Any]:
    queue = PublishQueue(Path(queue_db))
    statuses = [status_filter] if status_filter else None
    jobs = [_serialize_admin_job(job) for job in queue.list_jobs(limit=jobs_limit, statuses=statuses)]
    dead_letters = [
        _serialize_dead_letter(job)
        for job in queue.list_dead_letters(
            limit=dead_limit,
            root_cause=dead_root_cause,
            only_recoverable=dead_only_recoverable,
        )
    ]
    return {
        "queue_db": queue_db,
        "stats": queue.stats(),
        "jobs": jobs,
        "dead_letters": dead_letters,
        "dead_letter_breakdown": queue.dead_letter_breakdown(),
        "status_filter": status_filter,
        "jobs_limit": jobs_limit,
        "dead_limit": dead_limit,
        "dead_root_cause": dead_root_cause,
        "dead_only_recoverable": dead_only_recoverable,
    }


def _render_admin_html(
    *,
    state: dict[str, Any],
    queue_log: str,
    platforms: str,
    provider: str,
    live: bool,
    limit: int,
    batch_size: int,
    rate_limit_per_second: float,
    retry_base_seconds: int,
    retry_max_seconds: int,
    admin_token: str = "",
    message: str = "",
) -> str:
    stats = state.get("stats", {})
    dead_breakdown = state.get("dead_letter_breakdown", {})
    current_dead_cause = state.get("dead_root_cause", "")
    current_dead_only_recoverable = bool(state.get("dead_only_recoverable", False))
    jobs_rows = []
    for job in state.get("jobs", []):
        jobs_rows.append(
            "<tr>"
            f"<td>{job['id']}</td>"
            f"<td>{html.escape(job['platform'])}</td>"
            f"<td>{html.escape(job['status'])}</td>"
            f"<td>{job['attempts']}/{job['max_attempts']}</td>"
            f"<td>{html.escape(str(job['asset_id']))}</td>"
            f"<td>{html.escape(str(job['next_attempt_at']))}</td>"
            f"<td>{html.escape(str(job['updated_at']))}</td>"
            f"<td>{html.escape(str(job['last_error'] or ''))}</td>"
            "</tr>"
        )
    jobs_table = "".join(jobs_rows) or "<tr><td colspan='8'>No jobs</td></tr>"
    dead_token_hidden = (
        f"<input type='hidden' name='admin_token' value='{html.escape(admin_token)}' />"
        if admin_token
        else ""
    )

    dead_rows = []
    for item in state.get("dead_letters", []):
        dead_rows.append(
            "<tr>"
            f"<td>{item['id']}</td>"
            f"<td>{item['original_job_id']}</td>"
            f"<td>{html.escape(item['platform'])}</td>"
            f"<td>{item['attempts']}/{item['max_attempts']}</td>"
            f"<td>{html.escape(str(item['asset_id']))}</td>"
            f"<td>{html.escape(str(item.get('root_cause', 'unknown')))}</td>"
            f"<td>{'yes' if item.get('is_recoverable') else 'no'}</td>"
            f"<td>{html.escape(item['failed_at'])}</td>"
            f"<td>{html.escape(item['last_error'])}<br /><small>{html.escape(item.get('recommended_action', ''))}</small></td>"
            "<td>"
            f"<form method='post' action='/admin/requeue-dead-letter/{item['id']}'>"
            f"<input type='hidden' name='queue_db' value='{html.escape(state['queue_db'])}' />"
            f"<input type='hidden' name='queue_log' value='{html.escape(queue_log)}' />"
            f"<input type='hidden' name='platforms' value='{html.escape(platforms)}' />"
            f"<input type='hidden' name='provider' value='{html.escape(provider)}' />"
            f"<input type='hidden' name='limit' value='{limit}' />"
            f"<input type='hidden' name='batch_size' value='{batch_size}' />"
            f"<input type='hidden' name='rate_limit_per_second' value='{rate_limit_per_second}' />"
            f"<input type='hidden' name='retry_base_seconds' value='{retry_base_seconds}' />"
            f"<input type='hidden' name='retry_max_seconds' value='{retry_max_seconds}' />"
            f"<input type='hidden' name='live' value='{'on' if live else ''}' />"
            f"<input type='hidden' name='dead_root_cause' value='{html.escape(current_dead_cause)}' />"
            f"<input type='hidden' name='dead_only_recoverable' value='{'on' if current_dead_only_recoverable else ''}' />"
            f"{dead_token_hidden}"
            "<button type='submit'>Requeue</button>"
            "</form>"
            "</td>"
            "</tr>"
        )
    dead_table = "".join(dead_rows) or "<tr><td colspan='10'>No dead-letter jobs</td></tr>"

    message_html = (
        f"<div style='background:#eef7ff;border:1px solid #a7d1f7;padding:8px;margin-bottom:12px;'>"
        f"{html.escape(message)}</div>"
        if message
        else ""
    )

    admin_token_hidden = (
        f"<input type='hidden' name='admin_token' value='{html.escape(admin_token)}' />"
        if admin_token
        else ""
    )
    refresh_href = f"/admin?admin_token={html.escape(admin_token)}" if admin_token else "/admin"
    recoverable_checked = "checked" if current_dead_only_recoverable else ""

    breakdown_items = "".join(
        f"<li>{html.escape(cause)}: {count}</li>"
        for cause, count in dead_breakdown.items()
    ) or "<li>No dead-letter causes yet</li>"
    cause_options = ["<option value=''>all causes</option>"]
    for cause in dead_breakdown.keys():
        selected = "selected" if cause == current_dead_cause else ""
        cause_options.append(f"<option value='{html.escape(cause)}' {selected}>{html.escape(cause)}</option>")
    cause_options_html = "".join(cause_options)

    return f"""
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>Admin Panel | SMM 2026 AI Content Engine</title>
    <style>
      body {{ font-family: Arial, sans-serif; margin: 24px; max-width: 1200px; }}
      .grid {{ display:grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }}
      .cards {{ display:grid; grid-template-columns: repeat(7, minmax(110px, 1fr)); gap: 10px; margin: 14px 0; }}
      .card {{ border:1px solid #ddd; padding:8px; border-radius:6px; background:#fafafa; }}
      table {{ width:100%; border-collapse: collapse; margin-top: 10px; }}
      th, td {{ border:1px solid #ddd; padding:6px; font-size: 12px; vertical-align: top; }}
      th {{ background:#f4f4f4; text-align:left; }}
      input, select {{ width:100%; padding:6px; }}
      .section {{ margin-top: 20px; }}
      code {{ background:#f5f5f5; padding:2px 4px; }}
    </style>
  </head>
  <body>
    <h1>Admin Panel</h1>
    <p>Queue DB: <code>{html.escape(state['queue_db'])}</code></p>
    {message_html}
    <form method="post" action="/admin/process-queue">
      {admin_token_hidden}
      <div class="grid">
        <div><label>Queue DB</label><input type="text" name="queue_db" value="{html.escape(state['queue_db'])}" /></div>
        <div><label>Queue log</label><input type="text" name="queue_log" value="{html.escape(queue_log)}" /></div>
        <div><label>Platforms</label><input type="text" name="platforms" value="{html.escape(platforms)}" /></div>
        <div><label>Provider</label>
          <select name="provider">
            <option value="auto" {"selected" if provider=="auto" else ""}>auto</option>
            <option value="n8n" {"selected" if provider=="n8n" else ""}>n8n</option>
            <option value="make" {"selected" if provider=="make" else ""}>make</option>
            <option value="generic" {"selected" if provider=="generic" else ""}>generic</option>
          </select>
        </div>
        <div><label>Limit</label><input type="number" min="1" name="limit" value="{limit}" /></div>
        <div><label>Batch size</label><input type="number" min="1" name="batch_size" value="{batch_size}" /></div>
        <div><label>Rate limit req/sec</label><input type="number" min="0" step="0.1" name="rate_limit_per_second" value="{rate_limit_per_second}" /></div>
        <div><label>Retry base sec</label><input type="number" min="0" name="retry_base_seconds" value="{retry_base_seconds}" /></div>
        <div><label>Retry max sec</label><input type="number" min="0" name="retry_max_seconds" value="{retry_max_seconds}" /></div>
        <div style="display:flex;align-items:flex-end;"><label><input type="checkbox" name="live" {"checked" if live else ""} /> live mode</label></div>
      </div>
      <p><button type="submit">Process queue once</button> <a href="{refresh_href}">Refresh</a></p>
    </form>

    <div class="cards">
      <div class="card"><b>queued</b><br />{stats.get('queued', 0)}</div>
      <div class="card"><b>processing</b><br />{stats.get('processing', 0)}</div>
      <div class="card"><b>retry</b><br />{stats.get('retry', 0)}</div>
      <div class="card"><b>success</b><br />{stats.get('success', 0)}</div>
      <div class="card"><b>failed</b><br />{stats.get('failed', 0)}</div>
      <div class="card"><b>dead_letter</b><br />{stats.get('dead_letter', 0)}</div>
      <div class="card"><b>total</b><br />{stats.get('total', 0)}</div>
    </div>

    <div class="section">
      <h2>Recent jobs</h2>
      <table>
        <thead><tr><th>ID</th><th>Platform</th><th>Status</th><th>Attempts</th><th>Asset</th><th>Next</th><th>Updated</th><th>Error</th></tr></thead>
        <tbody>{jobs_table}</tbody>
      </table>
    </div>

    <div class="section">
      <h2>Dead-letter queue</h2>
      <p><b>Cause breakdown:</b></p>
      <ul>{breakdown_items}</ul>
      <form method="post" action="/admin/requeue-dead-letter-bulk">
        {admin_token_hidden}
        <input type='hidden' name='queue_db' value='{html.escape(state['queue_db'])}' />
        <input type='hidden' name='queue_log' value='{html.escape(queue_log)}' />
        <input type='hidden' name='platforms' value='{html.escape(platforms)}' />
        <input type='hidden' name='provider' value='{html.escape(provider)}' />
        <input type='hidden' name='limit' value='{limit}' />
        <input type='hidden' name='batch_size' value='{batch_size}' />
        <input type='hidden' name='rate_limit_per_second' value='{rate_limit_per_second}' />
        <input type='hidden' name='retry_base_seconds' value='{retry_base_seconds}' />
        <input type='hidden' name='retry_max_seconds' value='{retry_max_seconds}' />
        <input type='hidden' name='live' value='{'on' if live else ''}' />
        <input type='hidden' name='dead_root_cause' value='{html.escape(current_dead_cause)}' />
        <input type='hidden' name='dead_only_recoverable' value='{'on' if current_dead_only_recoverable else ''}' />
        <label>Root cause filter</label>
        <select name="root_cause">{cause_options_html}</select>
        <label>Bulk limit</label>
        <input type="number" min="1" name="bulk_limit" value="50" />
        <label><input type="checkbox" name="only_recoverable" {recoverable_checked} /> only recoverable causes</label>
        <button type="submit">Requeue filtered dead-letter jobs</button>
      </form>
      <form method="post" action="/admin/requeue-dead-letter-bulk" style="margin-top:8px;">
        {admin_token_hidden}
        <input type='hidden' name='queue_db' value='{html.escape(state['queue_db'])}' />
        <input type='hidden' name='queue_log' value='{html.escape(queue_log)}' />
        <input type='hidden' name='platforms' value='{html.escape(platforms)}' />
        <input type='hidden' name='provider' value='{html.escape(provider)}' />
        <input type='hidden' name='limit' value='{limit}' />
        <input type='hidden' name='batch_size' value='{batch_size}' />
        <input type='hidden' name='rate_limit_per_second' value='{rate_limit_per_second}' />
        <input type='hidden' name='retry_base_seconds' value='{retry_base_seconds}' />
        <input type='hidden' name='retry_max_seconds' value='{retry_max_seconds}' />
        <input type='hidden' name='live' value='{'on' if live else ''}' />
        <input type='hidden' name='dead_root_cause' value='{html.escape(current_dead_cause)}' />
        <input type='hidden' name='dead_only_recoverable' value='{'on' if current_dead_only_recoverable else ''}' />
        <input type='hidden' name='bulk_limit' value='100' />
        <input type='hidden' name='only_recoverable' value='on' />
        <button type="submit">Auto-reanimate recoverable dead letters</button>
      </form>
      <table>
        <thead><tr><th>ID</th><th>Original job</th><th>Platform</th><th>Attempts</th><th>Asset</th><th>Root cause</th><th>Recoverable</th><th>Failed at</th><th>Error / action</th><th>Action</th></tr></thead>
        <tbody>{dead_table}</tbody>
      </table>
    </div>
  </body>
</html>
"""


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
    active_assets = _select_active_assets(
        result.assets,
        top_k_assets=payload.top_k_assets,
        score_threshold=payload.score_threshold,
    )

    publish_data = None
    if payload.publish_buffer or payload.publish_telegram:
        publisher, warnings = build_publisher_from_env(
            use_buffer=payload.publish_buffer,
            use_telegram=payload.publish_telegram,
            dry_run=not payload.publish_live,
        )
        if publisher is not None:
            report = publisher.publish_assets(active_assets)
            report.warnings.extend(warnings)
            publish_data = report.to_dict()
        elif warnings:
            publish_data = {"dry_run": not payload.publish_live, "events": [], "warnings": warnings}

    queue_report = None
    if payload.queue_platforms.strip():
        queue_platforms = parse_platforms(payload.queue_platforms)
        queue = PublishQueue(Path(payload.queue_db))
        enqueue_report = queue.enqueue_assets_report(
            assets=active_assets,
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
        "active_assets_count": len(active_assets),
        "content_package_count": len(result.content_packages),
        "lead_attribution_events_count": len(result.lead_attribution_events),
        "calendar_items": len(result.calendar),
        "pipeline_profile_source": result.pipeline_profile.get("source", "unknown"),
        "quick_wins": result.metadata.get("quick_wins", {}),
        "top_k_assets": payload.top_k_assets,
        "score_threshold": payload.score_threshold,
        "output_paths": {name: str(path) for name, path in paths.items()},
        "publish_report": publish_data,
        "queue_report": queue_report,
        "metadata": result.metadata,
    }


def _process_queue_admin(payload: AdminProcessPayload) -> dict[str, Any]:
    queue = PublishQueue(Path(payload.queue_db))
    platforms = parse_platforms(payload.platforms)
    connectors, warnings = build_social_connectors_from_env(platforms, provider=payload.provider)
    logger = configure_queue_logger(Path(payload.queue_log))
    summary = process_queue_once(
        queue=queue,
        connectors=connectors,
        dry_run=not payload.live,
        limit=payload.limit,
        batch_size=payload.batch_size,
        rate_limit_per_second=payload.rate_limit_per_second,
        retry_base_seconds=payload.retry_base_seconds,
        retry_max_seconds=payload.retry_max_seconds,
        logger=logger,
    )
    return {
        "summary": summary,
        "warnings": warnings,
        "stats": queue.stats(),
        "platforms": platforms,
        "queue_db": payload.queue_db,
        "queue_log": payload.queue_log,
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

    top_assets_html = ""
    top_assets = report.get("quick_wins", {}).get("top_scored_assets", [])
    if top_assets:
        rows = []
        for item in top_assets:
            rows.append(
                "<li>"
                f"{html.escape(item['asset_id'])} | "
                f"{html.escape(item['platform'])}/{html.escape(item['format'])} | "
                f"intent={html.escape(item['intent'])} | "
                f"score={html.escape(str(item['predicted_profit_score']))}"
                "</li>"
            )
        top_assets_html = "<h2>Quick wins: top scored assets</h2><ul>" + "".join(rows) + "</ul>"

    return f"""
<!doctype html>
<html>
  <head><meta charset="utf-8" /><title>Generation Result</title></head>
  <body style="font-family: Arial, sans-serif; margin: 24px; max-width: 980px;">
    <h1>Generation completed</h1>
    <p><b>Summary:</b> {html.escape(report["summary"])}</p>
    <p><b>Assets:</b> {report["assets_count"]} | <b>Active assets:</b> {report.get("active_assets_count", 0)} | <b>Packages:</b> {report.get("content_package_count", 0)} | <b>Attribution events:</b> {report.get("lead_attribution_events_count", 0)} | <b>Calendar items:</b> {report["calendar_items"]}</p>
    <p><b>Pipeline profile:</b> <code>{html.escape(str(report.get("pipeline_profile_source", "unknown")))}</code></p>
    <p><b>Quick-win filters:</b> top_k={report.get("top_k_assets", 0)}, score_threshold={report.get("score_threshold", 0)}</p>
    {top_assets_html}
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


def _client_portal_store() -> ClientPortalStore:
    db_path_raw = os.getenv("CLIENT_PORTAL_DB", DEFAULT_CLIENT_PORTAL_DB)
    return ClientPortalStore(resolve_client_portal_db_path(db_path_raw))


def _client_user_from_request(
    request: Request,
    *,
    store: ClientPortalStore,
) -> dict[str, Any] | None:
    session_token = request.cookies.get(CLIENT_SESSION_COOKIE, "").strip()
    return store.get_user_by_session(session_token)


def _set_client_session_cookie(response: Response, *, token: str) -> None:
    response.set_cookie(
        key=CLIENT_SESSION_COOKIE,
        value=token,
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="lax",
    )


def _clear_client_session_cookie(response: Response) -> None:
    response.delete_cookie(CLIENT_SESSION_COOKIE)


def _render_client_auth_html(
    *,
    mode: Literal["login", "register"],
    message: str = "",
    email: str = "",
) -> str:
    title = "Client login" if mode == "login" else "Client registration"
    subtitle = (
        "Sign in to your client cabinet."
        if mode == "login"
        else "Create your account to manage projects."
    )
    submit_label = "Sign in" if mode == "login" else "Create account"
    switch_link = (
        "<p>No account yet? <a href='/app/register'>Create account</a></p>"
        if mode == "login"
        else "<p>Already have account? <a href='/app/login'>Sign in</a></p>"
    )
    confirm_password_field = (
        "<label>Confirm password</label>"
        "<input type='password' name='confirm_password' required minlength='8' />"
        if mode == "register"
        else ""
    )
    message_html = (
        "<div style='background:#fff7e6;border:1px solid #ffd591;padding:10px;margin-bottom:12px;'>"
        f"{html.escape(message)}"
        "</div>"
        if message
        else ""
    )
    action = "/app/login" if mode == "login" else "/app/register"
    return f"""
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>{html.escape(title)} | SMM 2026 AI Content Engine</title>
    <style>
      body {{ font-family: Arial, sans-serif; margin: 24px; max-width: 560px; }}
      input {{ width:100%; padding:8px; margin:6px 0 12px; }}
      button {{ padding:8px 14px; }}
      .muted {{ color:#666; }}
    </style>
  </head>
  <body>
    <h1>{html.escape(title)}</h1>
    <p class="muted">{html.escape(subtitle)}</p>
    {message_html}
    <form method="post" action="{action}">
      <label>Email</label>
      <input type="email" name="email" value="{html.escape(email)}" required />
      <label>Password</label>
      <input type="password" name="password" required minlength="8" />
      {confirm_password_field}
      <button type="submit">{html.escape(submit_label)}</button>
    </form>
    {switch_link}
    <p><a href="/">Back to generator</a></p>
  </body>
</html>
"""


def _render_client_dashboard_html(
    *,
    user: dict[str, Any],
    projects: list[dict[str, Any]],
    portfolio_summary: dict[str, Any],
    onboarding_status: dict[str, Any],
    subscription_status: dict[str, Any],
    message: str = "",
) -> str:
    rows = []
    for project in projects:
        role = str(project.get("my_role", "read_only"))
        rows.append(
            "<tr>"
            f"<td>{project['id']}</td>"
            f"<td>{html.escape(project['name'])}</td>"
            f"<td>{html.escape(role)}</td>"
            f"<td>{html.escape(project['niche'])}</td>"
            f"<td>{html.escape(project['lead_offer'])}</td>"
            f"<td>{html.escape(project['updated_at'])}</td>"
            f"<td><a href='/app/projects/{project['id']}'>Open</a></td>"
            "</tr>"
        )
    projects_table = "".join(rows) or "<tr><td colspan='7'>No projects yet.</td></tr>"
    message_html = (
        "<div style='background:#eef7ff;border:1px solid #a7d1f7;padding:10px;margin-bottom:12px;'>"
        f"{html.escape(message)}"
        "</div>"
        if message
        else ""
    )
    sales_cards = (
        "<div class='cards'>"
        f"<div class='card'><b>Projects</b><br />{int(portfolio_summary.get('projects_count', 0))}</div>"
        f"<div class='card'><b>Leads</b><br />{int(portfolio_summary.get('leads', 0))}</div>"
        f"<div class='card'><b>Sales</b><br />{int(portfolio_summary.get('sales', 0))}</div>"
        f"<div class='card'><b>Revenue</b><br />${float(portfolio_summary.get('revenue', 0.0)):.2f}</div>"
        f"<div class='card'><b>Ad cost</b><br />${float(portfolio_summary.get('ad_cost', 0.0)):.2f}</div>"
        f"<div class='card'><b>Profit</b><br />${float(portfolio_summary.get('profit', 0.0)):.2f}</div>"
        f"<div class='card'><b>ROI %</b><br />{float(portfolio_summary.get('roi_percent', 0.0)):.2f}</div>"
        "</div>"
    )
    onboarding_rows = []
    for step in onboarding_status.get("steps", []):
        done = bool(step.get("done"))
        onboarding_rows.append(
            "<tr>"
            f"<td>{'done' if done else 'todo'}</td>"
            f"<td>{html.escape(str(step.get('title', '')))}</td>"
            f"<td><a href='{html.escape(str(step.get('action_path', '/app/onboarding')))}'>Open</a></td>"
            "</tr>"
        )
    onboarding_table = "".join(onboarding_rows) or "<tr><td colspan='3'>No onboarding steps.</td></tr>"
    next_step = onboarding_status.get("next_step")
    next_action_html = (
        f"<p><a href='{html.escape(str(next_step.get('action_path', '/app/onboarding')))}'>"
        "Continue onboarding</a></p>"
        if isinstance(next_step, dict)
        else "<p><b>Onboarding completed.</b></p>"
    )
    onboarding_summary_html = (
        "<div style='border:1px solid #d9d9d9;border-radius:6px;padding:10px;background:#fafafa;margin:14px 0;'>"
        "<h2 style='margin-top:0;'>Onboarding 1-2-3</h2>"
        f"<p>Progress: <b>{int(onboarding_status.get('progress_percent', 0))}%</b> "
        f"({int(onboarding_status.get('completed_steps', 0))}/{int(onboarding_status.get('total_steps', 3))} steps)</p>"
        f"{next_action_html}"
        "<p><a href='/app/onboarding'>Open onboarding wizard</a></p>"
        "<table><thead><tr><th>Status</th><th>Step</th><th>Action</th></tr></thead>"
        f"<tbody>{onboarding_table}</tbody></table>"
        "</div>"
    )
    current_plan = str(subscription_status.get("plan", "starter"))
    generation_used = int(subscription_status.get("generation_used_this_month", 0))
    generation_limit = int(subscription_status.get("monthly_generation_limit", 0))
    owned_projects = int(subscription_status.get("owned_project_count", 0))
    project_limit = int(subscription_status.get("project_limit", 0))
    plan_options_html = "".join(
        (
            f"<option value='{html.escape(plan_key)}' "
            f"{'selected' if plan_key == current_plan else ''}>"
            f"{html.escape(plan_key)} (projects={plan_config['project_limit']}, "
            f"generation/mo={plan_config['monthly_generation_limit']})"
            "</option>"
        )
        for plan_key, plan_config in PLAN_CATALOG.items()
    )
    subscription_html = (
        "<div style='border:1px solid #d9d9d9;border-radius:6px;padding:10px;background:#fafafa;margin:14px 0;'>"
        "<h2 style='margin-top:0;'>Plan & limits</h2>"
        f"<p>Current plan: <b>{html.escape(current_plan)}</b> | status: "
        f"<b>{html.escape(str(subscription_status.get('status', 'active')))}</b></p>"
        f"<p>Projects used: <b>{owned_projects}/{project_limit}</b> | "
        f"Generation this month: <b>{generation_used}/{generation_limit}</b></p>"
        "<form method='post' action='/app/billing/update'>"
        "<label>Change plan</label>"
        f"<select name='plan'>{plan_options_html}</select>"
        "<button type='submit'>Update plan</button>"
        "</form>"
        "</div>"
    )
    return f"""
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>Client cabinet | SMM 2026 AI Content Engine</title>
    <style>
      body {{ font-family: Arial, sans-serif; margin: 24px; max-width: 980px; }}
      .grid {{ display:grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }}
      input {{ width:100%; padding:8px; margin:6px 0 12px; }}
      table {{ width:100%; border-collapse: collapse; margin-top: 12px; }}
      th, td {{ border:1px solid #ddd; padding:8px; font-size:13px; text-align:left; }}
      th {{ background:#f4f4f4; }}
      .muted {{ color:#666; }}
      button {{ padding:8px 14px; }}
      .cards {{ display:grid; grid-template-columns: repeat(7, minmax(110px, 1fr)); gap: 10px; margin: 14px 0; }}
      .card {{ border:1px solid #ddd; padding:8px; border-radius:6px; background:#fafafa; }}
    </style>
  </head>
  <body>
    <h1>Client cabinet</h1>
    <p class="muted">Signed in as: <b>{html.escape(str(user['email']))}</b></p>
    <p><a href="/">Generator</a> | <a href="/admin">Admin</a> | <a href="/app/logout">Logout</a></p>
    {message_html}
    {onboarding_summary_html}
    {subscription_html}
    <h2>Portfolio sales dashboard</h2>
    {sales_cards}
    <h2>Create project</h2>
    <form method="post" action="/app/projects">
      <div class="grid">
        <div>
          <label>Project name</label>
          <input type="text" name="name" required minlength="2" />
        </div>
        <div>
          <label>Niche</label>
          <input type="text" name="niche" placeholder="e.g. dental clinics" />
        </div>
        <div>
          <label>Lead offer</label>
          <input type="text" name="lead_offer" placeholder="e.g. free audit call" />
        </div>
      </div>
      <button type="submit">Create project</button>
    </form>
    <h2>Your projects</h2>
    <table>
      <thead>
        <tr><th>ID</th><th>Name</th><th>My role</th><th>Niche</th><th>Lead offer</th><th>Updated</th><th>Workspace</th></tr>
      </thead>
      <tbody>{projects_table}</tbody>
    </table>
  </body>
</html>
"""


def _render_client_onboarding_html(
    *,
    user: dict[str, Any],
    onboarding_status: dict[str, Any],
    message: str = "",
) -> str:
    message_html = (
        "<div style='background:#eef7ff;border:1px solid #a7d1f7;padding:10px;margin-bottom:12px;'>"
        f"{html.escape(message)}"
        "</div>"
        if message
        else ""
    )
    progress_percent = int(onboarding_status.get("progress_percent", 0))
    steps_rows = []
    for step in onboarding_status.get("steps", []):
        done = bool(step.get("done"))
        steps_rows.append(
            "<tr>"
            f"<td>{'done' if done else 'todo'}</td>"
            f"<td>{html.escape(str(step.get('title', '')))}</td>"
            f"<td><a href='{html.escape(str(step.get('action_path', '/app/dashboard')))}'>Go</a></td>"
            "</tr>"
        )
    steps_table = "".join(steps_rows) or "<tr><td colspan='3'>No steps.</td></tr>"
    completion_html = (
        "<p><b>Onboarding completed.</b> You can scale content and track ROI from your workspace.</p>"
        if bool(onboarding_status.get("is_completed"))
        else "<p><b>Onboarding in progress.</b> Complete all 3 steps to unlock full flow.</p>"
    )

    return f"""
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>Onboarding wizard | SMM 2026 AI Content Engine</title>
    <style>
      body {{ font-family: Arial, sans-serif; margin: 24px; max-width: 900px; }}
      .muted {{ color:#666; }}
      .progress-wrap {{ border:1px solid #ddd; border-radius:6px; overflow:hidden; margin: 10px 0 18px; }}
      .progress-bar {{ background:#4f46e5; color:#fff; padding:8px; width:{progress_percent}%; min-width: 120px; }}
      .grid {{ display:grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }}
      .card {{ border:1px solid #ddd; border-radius:6px; padding:12px; background:#fafafa; }}
      table {{ width:100%; border-collapse: collapse; margin-top: 12px; }}
      th, td {{ border:1px solid #ddd; padding:8px; font-size:13px; text-align:left; }}
      th {{ background:#f4f4f4; }}
      input {{ width:100%; padding:8px; margin:6px 0 12px; }}
      button {{ padding:8px 14px; }}
    </style>
  </head>
  <body>
    <h1>Onboarding 1-2-3</h1>
    <p class="muted">User: <b>{html.escape(str(user.get('email', '')))}</b></p>
    <p><a href="/app/dashboard">Back to dashboard</a> | <a href="/app/logout">Logout</a></p>
    {message_html}
    <div class="progress-wrap">
      <div class="progress-bar">{progress_percent}% complete</div>
    </div>
    {completion_html}
    <div class="grid">
      <div class="card">
        <h3>Step 1</h3>
        <p>Create first project.</p>
        <p>Use quick-start below or dashboard form.</p>
      </div>
      <div class="card">
        <h3>Step 2</h3>
        <p>Open project workspace.</p>
        <p>Run first generation from transcript.</p>
      </div>
      <div class="card">
        <h3>Step 3</h3>
        <p>Add first sales metrics.</p>
        <p>Track leads, sales, and ROI.</p>
      </div>
    </div>

    <h2>Current step status</h2>
    <table>
      <thead><tr><th>Status</th><th>Step</th><th>Action</th></tr></thead>
      <tbody>{steps_table}</tbody>
    </table>

    <h2>Quick-start project</h2>
    <form method="post" action="/app/onboarding/create-starter">
      <div class="grid">
        <div>
          <label>Project name</label>
          <input type="text" name="name" value="Starter Project" />
        </div>
        <div>
          <label>Niche</label>
          <input type="text" name="niche" value="coaching business" />
        </div>
        <div>
          <label>Lead offer</label>
          <input type="text" name="lead_offer" value="free audit call" />
        </div>
      </div>
      <button type="submit">Create starter project</button>
    </form>
  </body>
</html>
"""


def _render_client_project_html(
    *,
    user: dict[str, Any],
    project: dict[str, Any],
    members: list[dict[str, Any]],
    sales_summary: dict[str, Any],
    sales_entries: list[dict[str, Any]],
    project_runs: list[dict[str, Any]],
    subscription_status: dict[str, Any],
    message: str = "",
) -> str:
    role = str(project.get("my_role", "read_only"))
    can_write = can_write_project(role)
    can_manage_members = role == "owner"

    members_rows = []
    for member in members:
        members_rows.append(
            "<tr>"
            f"<td>{member['user_id']}</td>"
            f"<td>{html.escape(member['email'])}</td>"
            f"<td>{html.escape(member['role'])}</td>"
            f"<td>{html.escape(member['created_at'])}</td>"
            "</tr>"
        )
    members_table = "".join(members_rows) or "<tr><td colspan='4'>No members yet.</td></tr>"

    sales_rows = []
    for row in sales_entries:
        sales_rows.append(
            "<tr>"
            f"<td>{html.escape(row['period_date'])}</td>"
            f"<td>{row['impressions']}</td>"
            f"<td>{row['clicks']}</td>"
            f"<td>{row['leads']}</td>"
            f"<td>{row['sales']}</td>"
            f"<td>${float(row['revenue']):.2f}</td>"
            f"<td>${float(row['ad_cost']):.2f}</td>"
            f"<td>{html.escape(row['notes'])}</td>"
            "</tr>"
        )
    sales_table = "".join(sales_rows) or "<tr><td colspan='8'>No sales metrics yet.</td></tr>"
    run_rows = []
    for run in project_runs:
        run_rows.append(
            "<tr>"
            f"<td>{run['id']}</td>"
            f"<td>{html.escape(run['created_at'])}</td>"
            f"<td>{run['assets_count']}</td>"
            f"<td>{run['active_assets_count']}</td>"
            f"<td><code>{html.escape(run['output_json_path'])}</code></td>"
            "</tr>"
        )
    runs_table = "".join(run_rows) or "<tr><td colspan='5'>No generation runs yet.</td></tr>"

    message_html = (
        "<div style='background:#eef7ff;border:1px solid #a7d1f7;padding:10px;margin-bottom:12px;'>"
        f"{html.escape(message)}"
        "</div>"
        if message
        else ""
    )
    plan_name = html.escape(str(subscription_status.get("plan", "starter")))
    plan_projects = int(subscription_status.get("owned_project_count", 0))
    plan_project_limit = int(subscription_status.get("project_limit", 0))
    plan_generation_used = int(subscription_status.get("generation_used_this_month", 0))
    plan_generation_limit = int(subscription_status.get("monthly_generation_limit", 0))
    plan_box_html = (
        "<div style='border:1px solid #d9d9d9;border-radius:6px;padding:10px;background:#fafafa;margin:14px 0;'>"
        "<h2 style='margin-top:0;'>Plan guardrails</h2>"
        f"<p>Plan: <b>{plan_name}</b> | projects: <b>{plan_projects}/{plan_project_limit}</b> | "
        f"generation this month: <b>{plan_generation_used}/{plan_generation_limit}</b></p>"
        "<p><a href='/app/dashboard'>Upgrade or change plan</a></p>"
        "</div>"
    )

    member_form_html = (
        """
    <h2>Team roles (owner only)</h2>
    <form method="post" action="/app/projects/{project_id}/members">
      <div class="grid2">
        <div>
          <label>Member email</label>
          <input type="email" name="member_email" required />
        </div>
        <div>
          <label>Role</label>
          <select name="role">
            <option value="manager">manager</option>
            <option value="read_only">read_only</option>
          </select>
        </div>
      </div>
      <button type="submit">Add/update member role</button>
    </form>
""".replace("{project_id}", str(project["id"]))
        if can_manage_members
        else "<p class='muted'>Only owner can assign roles.</p>"
    )

    write_block_html = ""
    if can_write:
        today = dt.datetime.now(dt.UTC).date().isoformat()
        write_block_html = f"""
    <h2 id="run-generation">Run generation for this project</h2>
    <form method="post" action="/app/projects/{project['id']}/generate">
      <label>Transcript / long-form text</label>
      <textarea name="transcript" required placeholder="Paste transcript here..."></textarea>
      <div class="grid3">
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
        <div>
          <label>Days</label>
          <input type="number" min="1" name="days" value="14" />
        </div>
      </div>
      <div class="grid3">
        <div>
          <label>Top-K assets (0 = all)</label>
          <input type="number" min="0" name="top_k_assets" value="0" />
        </div>
        <div>
          <label>Score threshold</label>
          <input type="number" min="0" step="0.1" name="score_threshold" value="0" />
        </div>
        <div>
          <label>Queue platforms</label>
          <input type="text" name="queue_platforms" placeholder="instagram,tiktok,linkedin,x" />
        </div>
      </div>
      <div class="grid3">
        <div>
          <label>Tone</label>
          <input type="text" name="tone" value="direct and strategic" />
        </div>
        <div>
          <label>Pipeline profile path</label>
          <input type="text" name="pipeline_profile" value="pipeline_profile.yaml" />
        </div>
        <div>
          <label>Output dir override (optional)</label>
          <input type="text" name="output_dir" value="" />
        </div>
      </div>
      <label><input type="checkbox" name="queue_process_once" /> Process queue once now</label>
      <button type="submit">Generate for project</button>
    </form>

    <h2 id="sales-input">Sales metrics input</h2>
    <form method="post" action="/app/projects/{project['id']}/sales">
      <div class="grid4">
        <div><label>Date</label><input type="date" name="period_date" value="{today}" /></div>
        <div><label>Impressions</label><input type="number" min="0" name="impressions" value="0" /></div>
        <div><label>Clicks</label><input type="number" min="0" name="clicks" value="0" /></div>
        <div><label>Leads</label><input type="number" min="0" name="leads" value="0" /></div>
        <div><label>Sales</label><input type="number" min="0" name="sales" value="0" /></div>
        <div><label>Revenue</label><input type="number" min="0" step="0.01" name="revenue" value="0" /></div>
        <div><label>Ad cost</label><input type="number" min="0" step="0.01" name="ad_cost" value="0" /></div>
        <div><label>Notes</label><input type="text" name="notes" value="" /></div>
      </div>
      <button type="submit">Save sales metrics</button>
    </form>
"""
    else:
        write_block_html = "<p class='muted'>Your role is read_only. Ask owner to upgrade access for edits.</p>"

    return f"""
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>Project workspace | SMM 2026 AI Content Engine</title>
    <style>
      body {{ font-family: Arial, sans-serif; margin: 24px; max-width: 1200px; }}
      .muted {{ color:#666; }}
      .grid2 {{ display:grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
      .grid3 {{ display:grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }}
      .grid4 {{ display:grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
      input, select, textarea {{ width:100%; padding:8px; margin:6px 0 12px; }}
      textarea {{ min-height: 140px; }}
      table {{ width:100%; border-collapse: collapse; margin-top: 10px; }}
      th, td {{ border:1px solid #ddd; padding:8px; font-size:13px; text-align:left; vertical-align: top; }}
      th {{ background:#f4f4f4; }}
      button {{ padding:8px 14px; }}
      .cards {{ display:grid; grid-template-columns: repeat(7, minmax(110px, 1fr)); gap: 10px; margin: 14px 0; }}
      .card {{ border:1px solid #ddd; padding:8px; border-radius:6px; background:#fafafa; }}
      .section {{ margin-top: 20px; }}
    </style>
  </head>
  <body>
    <h1>Project workspace: {html.escape(project['name'])}</h1>
    <p class="muted">
      Signed in as <b>{html.escape(str(user['email']))}</b> |
      role in this project: <b>{html.escape(role)}</b>
    </p>
    <p><a href="/app/dashboard">Back to dashboard</a> | <a href="/app/logout">Logout</a></p>
    {message_html}
    {plan_box_html}

    <div class="section">
      <h2>Project summary</h2>
      <p><b>Niche:</b> {html.escape(project['niche']) or '-'}</p>
      <p><b>Lead offer:</b> {html.escape(project['lead_offer']) or '-'}</p>
      <p><b>Updated:</b> {html.escape(project['updated_at'])}</p>
    </div>

    <div class="section">
      <h2>Sales dashboard</h2>
      <div class="cards">
        <div class="card"><b>Impressions</b><br />{int(sales_summary.get('impressions', 0))}</div>
        <div class="card"><b>Clicks</b><br />{int(sales_summary.get('clicks', 0))}</div>
        <div class="card"><b>Leads</b><br />{int(sales_summary.get('leads', 0))}</div>
        <div class="card"><b>Sales</b><br />{int(sales_summary.get('sales', 0))}</div>
        <div class="card"><b>Revenue</b><br />${float(sales_summary.get('revenue', 0.0)):.2f}</div>
        <div class="card"><b>Ad cost</b><br />${float(sales_summary.get('ad_cost', 0.0)):.2f}</div>
        <div class="card"><b>Profit</b><br />${float(sales_summary.get('profit', 0.0)):.2f}</div>
      </div>
      <p class="muted">
        ctr={float(sales_summary.get('ctr', 0.0)):.4f},
        click_to_lead={float(sales_summary.get('click_to_lead', 0.0)):.4f},
        lead_to_sale={float(sales_summary.get('lead_to_sale', 0.0)):.4f},
        cpl=${float(sales_summary.get('cpl', 0.0)):.2f},
        cpa=${float(sales_summary.get('cpa', 0.0)):.2f},
        roas={float(sales_summary.get('roas', 0.0)):.4f},
        roi={float(sales_summary.get('roi_percent', 0.0)):.2f}%
      </p>
    </div>

    <div class="section">
      <h2>Project members</h2>
      {member_form_html}
      <table>
        <thead><tr><th>User ID</th><th>Email</th><th>Role</th><th>Added</th></tr></thead>
        <tbody>{members_table}</tbody>
      </table>
    </div>

    <div class="section">
      {write_block_html}
    </div>

    <div class="section">
      <h2>Recent generation runs</h2>
      <table>
        <thead><tr><th>Run ID</th><th>Created</th><th>Assets</th><th>Active assets</th><th>Output JSON</th></tr></thead>
        <tbody>{runs_table}</tbody>
      </table>
    </div>

    <div class="section">
      <h2>Sales metric history</h2>
      <table>
        <thead>
          <tr><th>Date</th><th>Impressions</th><th>Clicks</th><th>Leads</th><th>Sales</th><th>Revenue</th><th>Ad cost</th><th>Notes</th></tr>
        </thead>
        <tbody>{sales_table}</tbody>
      </table>
    </div>
  </body>
</html>
"""


def _render_client_project_page(
    *,
    store: ClientPortalStore,
    user: dict[str, Any],
    project_id: int,
    message: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    project = store.get_project_for_user(user_id=int(user["id"]), project_id=project_id)
    if project is None:
        return HTMLResponse(
            "<html><body><h2>Project not found</h2><p><a href='/app/dashboard'>Back</a></p></body></html>",
            status_code=404,
        )
    members = store.list_project_members(project_id=project_id)
    sales_summary = store.project_sales_summary(project_id=project_id)
    sales_entries = store.list_sales_metrics(project_id=project_id, limit=50)
    project_runs = store.list_project_runs(project_id=project_id, limit=20)
    subscription_status = store.get_subscription(user_id=int(user["id"]))
    can_create_project_ok, _reason, subscription_plus = store.can_create_project(user_id=int(user["id"]))
    subscription_status = {**subscription_status, **subscription_plus}
    subscription_status["can_create_project"] = can_create_project_ok
    return HTMLResponse(
        _render_client_project_html(
            user=user,
            project=project,
            members=members,
            sales_summary=sales_summary,
            sales_entries=sales_entries,
            project_runs=project_runs,
            subscription_status=subscription_status,
            message=message,
        ),
        status_code=status_code,
    )


@app.get("/app")
def client_app_entry(request: Request) -> RedirectResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    target = "/app/dashboard" if user is not None else "/app/login"
    return RedirectResponse(url=target, status_code=303)


@app.get("/app/onboarding", response_class=HTMLResponse)
def client_onboarding(request: Request) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    onboarding_status = store.onboarding_status(user_id=int(user["id"]))
    return HTMLResponse(
        _render_client_onboarding_html(
            user=user,
            onboarding_status=onboarding_status,
        )
    )


@app.post("/app/onboarding/create-starter", response_class=HTMLResponse)
def client_onboarding_create_starter(
    request: Request,
    name: str = Form("Starter Project"),
    niche: str = Form("coaching business"),
    lead_offer: str = Form("free audit call"),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    ok, message, _project_id = store.create_project(
        user_id=int(user["id"]),
        name=name,
        niche=niche,
        lead_offer=lead_offer,
    )
    onboarding_status = store.onboarding_status(user_id=int(user["id"]))
    return HTMLResponse(
        _render_client_onboarding_html(
            user=user,
            onboarding_status=onboarding_status,
            message=message,
        ),
        status_code=200 if ok else 400,
    )


@app.post("/app/billing/update", response_class=HTMLResponse)
def client_billing_update(
    request: Request,
    plan: str = Form("starter"),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    ok, message = store.set_subscription_plan(user_id=int(user["id"]), plan=plan)
    projects = store.list_accessible_projects(user_id=int(user["id"]), limit=100)
    portfolio_summary = store.portfolio_sales_summary(user_id=int(user["id"]))
    onboarding_status = store.onboarding_status(user_id=int(user["id"]))
    _can_create, _reason, subscription_status = store.can_create_project(user_id=int(user["id"]))
    return HTMLResponse(
        _render_client_dashboard_html(
            user=user,
            projects=projects,
            portfolio_summary=portfolio_summary,
            onboarding_status=onboarding_status,
            subscription_status=subscription_status,
            message=message,
        ),
        status_code=200 if ok else 400,
    )


@app.get("/app/register", response_class=HTMLResponse)
def client_register_page() -> HTMLResponse:
    return HTMLResponse(_render_client_auth_html(mode="register"))


@app.post("/app/register", response_class=HTMLResponse)
def client_register_submit(
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
) -> HTMLResponse:
    if password != confirm_password:
        return HTMLResponse(
            _render_client_auth_html(
                mode="register",
                message="Passwords do not match.",
                email=email,
            ),
            status_code=400,
        )
    store = _client_portal_store()
    ok, message, user_id = store.create_user(email=email, password=password)
    if not ok or user_id is None:
        return HTMLResponse(
            _render_client_auth_html(mode="register", message=message, email=email),
            status_code=400,
        )

    session_token = store.create_session(user_id=user_id)
    response = RedirectResponse(url="/app/dashboard", status_code=303)
    _set_client_session_cookie(response, token=session_token)
    return response


@app.get("/app/login", response_class=HTMLResponse)
def client_login_page() -> HTMLResponse:
    return HTMLResponse(_render_client_auth_html(mode="login"))


@app.post("/app/login", response_class=HTMLResponse)
def client_login_submit(
    email: str = Form(...),
    password: str = Form(...),
) -> HTMLResponse:
    store = _client_portal_store()
    user = store.authenticate_user(email=email, password=password)
    if user is None:
        return HTMLResponse(
            _render_client_auth_html(
                mode="login",
                message="Invalid email or password.",
                email=email,
            ),
            status_code=401,
        )

    session_token = store.create_session(user_id=int(user["id"]))
    response = RedirectResponse(url="/app/dashboard", status_code=303)
    _set_client_session_cookie(response, token=session_token)
    return response


@app.get("/app/logout")
def client_logout(request: Request) -> RedirectResponse:
    store = _client_portal_store()
    session_token = request.cookies.get(CLIENT_SESSION_COOKIE, "").strip()
    if session_token:
        store.invalidate_session(session_token)
    response = RedirectResponse(url="/app/login", status_code=303)
    _clear_client_session_cookie(response)
    return response


@app.get("/app/dashboard", response_class=HTMLResponse)
def client_dashboard(request: Request) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    projects = store.list_accessible_projects(user_id=int(user["id"]), limit=100)
    portfolio_summary = store.portfolio_sales_summary(user_id=int(user["id"]))
    onboarding_status = store.onboarding_status(user_id=int(user["id"]))
    _can_create, _reason, subscription_status = store.can_create_project(user_id=int(user["id"]))
    return HTMLResponse(
        _render_client_dashboard_html(
            user=user,
            projects=projects,
            portfolio_summary=portfolio_summary,
            onboarding_status=onboarding_status,
            subscription_status=subscription_status,
        )
    )


@app.post("/app/projects", response_class=HTMLResponse)
def client_create_project(
    request: Request,
    name: str = Form(...),
    niche: str = Form(""),
    lead_offer: str = Form(""),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)

    ok, message, _project_id = store.create_project(
        user_id=int(user["id"]),
        name=name,
        niche=niche,
        lead_offer=lead_offer,
    )
    projects = store.list_accessible_projects(user_id=int(user["id"]), limit=100)
    portfolio_summary = store.portfolio_sales_summary(user_id=int(user["id"]))
    onboarding_status = store.onboarding_status(user_id=int(user["id"]))
    _can_create, _reason, subscription_status = store.can_create_project(user_id=int(user["id"]))
    return HTMLResponse(
        _render_client_dashboard_html(
            user=user,
            projects=projects,
            portfolio_summary=portfolio_summary,
            onboarding_status=onboarding_status,
            subscription_status=subscription_status,
            message=message,
        ),
        status_code=200 if ok else 400,
    )


@app.get("/app/projects/{project_id}", response_class=HTMLResponse)
def client_project_workspace(
    request: Request,
    project_id: int,
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    return _render_client_project_page(
        store=store,
        user=user,
        project_id=project_id,
    )


@app.post("/app/projects/{project_id}/members", response_class=HTMLResponse)
def client_project_members_update(
    request: Request,
    project_id: int,
    member_email: str = Form(...),
    role: str = Form("manager"),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    project = store.get_project_for_user(user_id=int(user["id"]), project_id=project_id)
    if project is None:
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Project not found.",
            status_code=404,
        )
    if str(project.get("my_role", "read_only")) != "owner":
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Only owner can manage roles.",
            status_code=403,
        )
    ok, message = store.upsert_project_member(
        owner_user_id=int(user["id"]),
        project_id=project_id,
        member_email=member_email,
        role=role,
    )
    return _render_client_project_page(
        store=store,
        user=user,
        project_id=project_id,
        message=message,
        status_code=200 if ok else 400,
    )


@app.post("/app/projects/{project_id}/sales", response_class=HTMLResponse)
def client_project_sales_submit(
    request: Request,
    project_id: int,
    period_date: str = Form(""),
    impressions: int = Form(0),
    clicks: int = Form(0),
    leads: int = Form(0),
    sales: int = Form(0),
    revenue: float = Form(0.0),
    ad_cost: float = Form(0.0),
    notes: str = Form(""),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    project = store.get_project_for_user(user_id=int(user["id"]), project_id=project_id)
    if project is None:
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Project not found.",
            status_code=404,
        )
    if not can_write_project(str(project.get("my_role", "read_only"))):
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Only owner/manager can add sales metrics.",
            status_code=403,
        )
    ok, message, _row_id = store.record_sales_metrics(
        project_id=project_id,
        period_date=period_date,
        impressions=max(0, int(impressions)),
        clicks=max(0, int(clicks)),
        leads=max(0, int(leads)),
        sales=max(0, int(sales)),
        revenue=max(0.0, float(revenue)),
        ad_cost=max(0.0, float(ad_cost)),
        notes=notes,
    )
    return _render_client_project_page(
        store=store,
        user=user,
        project_id=project_id,
        message=message,
        status_code=200 if ok else 400,
    )


@app.post("/app/projects/{project_id}/generate", response_class=HTMLResponse)
def client_project_generate(
    request: Request,
    project_id: int,
    transcript: str = Form(...),
    provider: str = Form("heuristic"),
    model: str = Form("gpt-4o-mini"),
    days: int = Form(14),
    top_k_assets: int = Form(0),
    score_threshold: float = Form(0),
    tone: str = Form("direct and strategic"),
    pipeline_profile: str = Form("pipeline_profile.yaml"),
    output_dir: str = Form(""),
    queue_platforms: str = Form(""),
    queue_process_once: str | None = Form(default=None),
) -> HTMLResponse:
    store = _client_portal_store()
    user = _client_user_from_request(request, store=store)
    if user is None:
        return RedirectResponse(url="/app/login", status_code=303)
    project = store.get_project_for_user(user_id=int(user["id"]), project_id=project_id)
    if project is None:
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Project not found.",
            status_code=404,
        )
    if not can_write_project(str(project.get("my_role", "read_only"))):
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message="Only owner/manager can run generation for a project.",
            status_code=403,
        )
    can_run_generation, generation_reason, _subscription = store.can_run_generation(
        user_id=int(user["id"])
    )
    if not can_run_generation:
        return _render_client_project_page(
            store=store,
            user=user,
            project_id=project_id,
            message=generation_reason or "Generation limit reached.",
            status_code=403,
        )

    provider_value = provider if provider in ("heuristic", "openai") else "heuristic"
    base_output_dir = output_dir.strip() or f"output/client_projects/{project_id}"
    queue_db = str(Path(base_output_dir) / "publish_queue.db")
    queue_log = str(Path(base_output_dir) / "publish_queue.log")

    payload = GeneratePayload(
        transcript=transcript,
        provider=provider_value,
        model=model,
        days=max(1, int(days)),
        brand=str(project.get("name", "Project")).strip() or "Project",
        audience=str(project.get("niche", "")).strip() or "SMBs and creators",
        tone=tone.strip() or "direct and strategic",
        lead_offer=str(project.get("lead_offer", "")).strip() or "AI Content Engine checklist",
        output_dir=base_output_dir,
        pipeline_profile=pipeline_profile.strip() or "pipeline_profile.yaml",
        top_k_assets=max(0, int(top_k_assets)),
        score_threshold=max(0.0, float(score_threshold)),
        publish_buffer=False,
        publish_telegram=False,
        publish_live=False,
        queue_platforms=queue_platforms.strip(),
        queue_db=queue_db,
        queue_log=queue_log,
        queue_max_attempts=5,
        queue_limit=50,
        queue_batch_size=20,
        queue_rate_limit_per_second=0.0,
        queue_retry_base_seconds=5,
        queue_retry_max_seconds=300,
        queue_process_once=queue_process_once is not None and queue_process_once != "",
        orchestration_provider="auto",
    )
    try:
        report = _run_generation(payload)
        output_json = report.get("output_paths", {}).get("json", "")
        run_id = store.record_project_run(
            project_id=project_id,
            user_id=int(user["id"]),
            output_json_path=str(output_json),
            assets_count=int(report.get("assets_count", 0)),
            active_assets_count=int(report.get("active_assets_count", 0)),
        )
        message = (
            "Generation done: "
            f"run_id={run_id}, "
            f"assets={report.get('assets_count', 0)}, "
            f"active={report.get('active_assets_count', 0)}, "
            f"output={output_json}"
        )
        status_code = 200
    except (ValueError, RuntimeError) as exc:
        message = f"Generation error: {exc}"
        status_code = 400

    return _render_client_project_page(
        store=store,
        user=user,
        project_id=project_id,
        message=message,
        status_code=status_code,
    )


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
    top_k_assets: int = Form(0),
    score_threshold: float = Form(0),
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
        top_k_assets=max(0, int(top_k_assets)),
        score_threshold=max(0.0, float(score_threshold)),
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


@app.get("/admin", response_class=HTMLResponse)
def admin_panel(
    queue_db: str = Query(default=ADMIN_DEFAULT_QUEUE_DB),
    queue_log: str = Query(default=ADMIN_DEFAULT_QUEUE_LOG),
    platforms: str = Query(default=ADMIN_DEFAULT_PLATFORMS),
    provider: str = Query(default="auto"),
    live: bool = Query(default=False),
    limit: int = Query(default=50, ge=1),
    batch_size: int = Query(default=20, ge=1),
    rate_limit_per_second: float = Query(default=0.0, ge=0),
    retry_base_seconds: int = Query(default=5, ge=0),
    retry_max_seconds: int = Query(default=300, ge=0),
    dead_root_cause: str = Query(default=""),
    dead_only_recoverable: bool = Query(default=False),
    auth: dict[str, Any] = Depends(require_admin_auth),
) -> HTMLResponse:
    state = _admin_state(
        queue_db=queue_db,
        dead_root_cause=dead_root_cause,
        dead_only_recoverable=dead_only_recoverable,
    )
    return HTMLResponse(
        _render_admin_html(
            state=state,
            queue_log=queue_log,
            platforms=platforms,
            provider=provider if provider in ("auto", "n8n", "make", "generic") else "auto",
            live=live,
            limit=limit,
            batch_size=batch_size,
            rate_limit_per_second=rate_limit_per_second,
            retry_base_seconds=retry_base_seconds,
            retry_max_seconds=retry_max_seconds,
            admin_token=str(auth.get("token", "")),
        )
    )


@app.post("/admin/process-queue", response_class=HTMLResponse)
def admin_process_queue(
    queue_db: str = Form(ADMIN_DEFAULT_QUEUE_DB),
    queue_log: str = Form(ADMIN_DEFAULT_QUEUE_LOG),
    platforms: str = Form(ADMIN_DEFAULT_PLATFORMS),
    provider: str = Form("auto"),
    live: str | None = Form(default=None),
    limit: int = Form(50),
    batch_size: int = Form(20),
    rate_limit_per_second: float = Form(0),
    retry_base_seconds: int = Form(5),
    retry_max_seconds: int = Form(300),
    auth: dict[str, Any] = Depends(require_admin_auth),
) -> HTMLResponse:
    provider_value = provider if provider in ("auto", "n8n", "make", "generic") else "auto"
    payload = AdminProcessPayload(
        queue_db=queue_db,
        queue_log=queue_log,
        platforms=platforms,
        provider=provider_value,
        live=live is not None and live != "",
        limit=max(1, int(limit)),
        batch_size=max(1, int(batch_size)),
        rate_limit_per_second=max(0.0, float(rate_limit_per_second)),
        retry_base_seconds=max(0, int(retry_base_seconds)),
        retry_max_seconds=max(0, int(retry_max_seconds)),
    )
    try:
        process_result = _process_queue_admin(payload)
        message = (
            f"Queue processed: {process_result['summary']}. "
            f"Warnings: {process_result['warnings']}"
        )
    except (ValueError, RuntimeError) as exc:
        message = f"Queue processing error: {exc}"

    state = _admin_state(queue_db=queue_db)
    return HTMLResponse(
        _render_admin_html(
            state=state,
            queue_log=queue_log,
            platforms=platforms,
            provider=provider_value,
            live=payload.live,
            limit=payload.limit,
            batch_size=payload.batch_size,
            rate_limit_per_second=payload.rate_limit_per_second,
            retry_base_seconds=payload.retry_base_seconds,
            retry_max_seconds=payload.retry_max_seconds,
            admin_token=str(auth.get("token", "")),
            message=message,
        )
    )


@app.post("/admin/requeue-dead-letter/{dead_letter_id}", response_class=HTMLResponse)
def admin_requeue_dead_letter(
    dead_letter_id: int,
    queue_db: str = Form(ADMIN_DEFAULT_QUEUE_DB),
    queue_log: str = Form(ADMIN_DEFAULT_QUEUE_LOG),
    platforms: str = Form(ADMIN_DEFAULT_PLATFORMS),
    provider: str = Form("auto"),
    live: str | None = Form(default=None),
    limit: int = Form(50),
    batch_size: int = Form(20),
    rate_limit_per_second: float = Form(0),
    retry_base_seconds: int = Form(5),
    retry_max_seconds: int = Form(300),
    dead_root_cause: str = Form(""),
    dead_only_recoverable: str | None = Form(default=None),
    auth: dict[str, Any] = Depends(require_admin_auth),
) -> HTMLResponse:
    queue = PublishQueue(Path(queue_db))
    ok, message = queue.requeue_dead_letter(dead_letter_id)
    state = _admin_state(
        queue_db=queue_db,
        dead_root_cause=dead_root_cause,
        dead_only_recoverable=dead_only_recoverable is not None and dead_only_recoverable != "",
    )
    provider_value = provider if provider in ("auto", "n8n", "make", "generic") else "auto"
    full_message = f"{'OK' if ok else 'ERROR'}: {message}"
    return HTMLResponse(
        _render_admin_html(
            state=state,
            queue_log=queue_log,
            platforms=platforms,
            provider=provider_value,
            live=live is not None and live != "",
            limit=max(1, int(limit)),
            batch_size=max(1, int(batch_size)),
            rate_limit_per_second=max(0.0, float(rate_limit_per_second)),
            retry_base_seconds=max(0, int(retry_base_seconds)),
            retry_max_seconds=max(0, int(retry_max_seconds)),
            admin_token=str(auth.get("token", "")),
            message=full_message,
        )
    )


@app.post("/admin/requeue-dead-letter-bulk", response_class=HTMLResponse)
def admin_requeue_dead_letter_bulk(
    queue_db: str = Form(ADMIN_DEFAULT_QUEUE_DB),
    queue_log: str = Form(ADMIN_DEFAULT_QUEUE_LOG),
    platforms: str = Form(ADMIN_DEFAULT_PLATFORMS),
    provider: str = Form("auto"),
    live: str | None = Form(default=None),
    limit: int = Form(50),
    batch_size: int = Form(20),
    rate_limit_per_second: float = Form(0),
    retry_base_seconds: int = Form(5),
    retry_max_seconds: int = Form(300),
    bulk_limit: int = Form(50),
    root_cause: str = Form(""),
    only_recoverable: str | None = Form(default=None),
    dead_root_cause: str = Form(""),
    dead_only_recoverable: str | None = Form(default=None),
    auth: dict[str, Any] = Depends(require_admin_auth),
) -> HTMLResponse:
    queue = PublishQueue(Path(queue_db))
    summary = queue.requeue_dead_letters_bulk(
        limit=max(1, int(bulk_limit)),
        root_cause=root_cause,
        only_recoverable=only_recoverable is not None and only_recoverable != "",
    )
    message = (
        "Bulk requeue finished: "
        f"attempted={summary['attempted']} requeued={summary['requeued']} failed={summary['failed']}"
    )
    state = _admin_state(
        queue_db=queue_db,
        dead_root_cause=dead_root_cause or root_cause,
        dead_only_recoverable=(
            dead_only_recoverable is not None and dead_only_recoverable != ""
        )
        or (only_recoverable is not None and only_recoverable != ""),
    )
    provider_value = provider if provider in ("auto", "n8n", "make", "generic") else "auto"
    return HTMLResponse(
        _render_admin_html(
            state=state,
            queue_log=queue_log,
            platforms=platforms,
            provider=provider_value,
            live=live is not None and live != "",
            limit=max(1, int(limit)),
            batch_size=max(1, int(batch_size)),
            rate_limit_per_second=max(0.0, float(rate_limit_per_second)),
            retry_base_seconds=max(0, int(retry_base_seconds)),
            retry_max_seconds=max(0, int(retry_max_seconds)),
            admin_token=str(auth.get("token", "")),
            message=message,
        )
    )


@app.get("/admin/api/state")
def admin_api_state(
    queue_db: str = Query(default=ADMIN_DEFAULT_QUEUE_DB),
    jobs_limit: int = Query(default=50, ge=1),
    dead_limit: int = Query(default=50, ge=1),
    status: str = Query(default=""),
    dead_root_cause: str = Query(default=""),
    dead_only_recoverable: bool = Query(default=False),
    _auth: dict[str, Any] = Depends(require_admin_auth),
) -> JSONResponse:
    state = _admin_state(
        queue_db=queue_db,
        jobs_limit=jobs_limit,
        dead_limit=dead_limit,
        status_filter=status,
        dead_root_cause=dead_root_cause,
        dead_only_recoverable=dead_only_recoverable,
    )
    return JSONResponse(state)


@app.post("/admin/api/process-queue")
def admin_api_process_queue(
    payload: AdminProcessPayload,
    _auth: dict[str, Any] = Depends(require_admin_auth),
) -> JSONResponse:
    try:
        result = _process_queue_admin(payload)
        return JSONResponse(result)
    except (ValueError, RuntimeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@app.post("/admin/api/requeue-dead-letter/{dead_letter_id}")
def admin_api_requeue_dead_letter(
    dead_letter_id: int,
    payload: AdminRequeuePayload,
    _auth: dict[str, Any] = Depends(require_admin_auth),
) -> JSONResponse:
    queue = PublishQueue(Path(payload.queue_db))
    ok, message = queue.requeue_dead_letter(dead_letter_id)
    return JSONResponse(
        {
            "ok": ok,
            "message": message,
            "state": _admin_state(queue_db=payload.queue_db),
        },
        status_code=200 if ok else 404,
    )


@app.post("/admin/api/requeue-dead-letter-bulk")
def admin_api_requeue_dead_letter_bulk(
    payload: AdminBulkRequeuePayload,
    _auth: dict[str, Any] = Depends(require_admin_auth),
) -> JSONResponse:
    queue = PublishQueue(Path(payload.queue_db))
    summary = queue.requeue_dead_letters_bulk(
        limit=payload.limit,
        root_cause=payload.root_cause,
        only_recoverable=payload.only_recoverable,
    )
    state = _admin_state(queue_db=payload.queue_db)
    return JSONResponse({"summary": summary, "state": state})


@app.post("/admin/api/auto-reanimate")
def admin_api_auto_reanimate(
    payload: AdminAutoReanimatePayload,
    _auth: dict[str, Any] = Depends(require_admin_auth),
) -> JSONResponse:
    queue = PublishQueue(Path(payload.queue_db))
    summary = queue.requeue_dead_letters_bulk(
        limit=payload.limit,
        root_cause="",
        only_recoverable=True,
    )
    state = _admin_state(queue_db=payload.queue_db)
    return JSONResponse({"summary": summary, "state": state})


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
