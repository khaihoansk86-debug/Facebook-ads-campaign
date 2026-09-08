# Project Structure

This workspace is split into two products that should evolve independently.

## Local Operations Tool

Path: `Notion-facebook-ads-Khai-Hoan-1.1.0/`

Purpose:

- Keep the offline planner/export workflow working.
- Provide both the Windows desktop GUI and the browser-based local planner.
- Create Notion drafts, export Facebook CSV files, and sync summaries to Supabase.

Important areas:

- `web_app.py` + `web_ui/`: local browser UI and HTTP API Dispatcher.
- `ads_core/`: extracted core modules for Planner validation, Meta Graph API, delivery diagnostics, Reviews, Presets, audience creation workflow, and PAUSED-only publish workflow.
- `ai_core/`: AI Assistant modules (Gemini API client, prompt orchestrator, creative image analysis, AI cost ledger).
- `.web_state/`: isolated runtime state directory (reviews, meta publish ledger, creative preview cache, AI cost ledger).
- `config/planner_bundles.json`: offline planner catalog currently in active development.
- `scripts/`: utility scripts and regression runners.
- `tests/`: Python unit/API tests and Playwright browser tests.
- `gui_app.py` + `bulk_ads_tool.py`: legacy-compatible desktop app and Notion/CSV fallbacks.

Rule:

- Keep planner validation and Meta write behavior in the local tool.
- Isolate runtime mutable state into `.web_state/`.
- Keep AI Assistant modules modular inside `ai_core/`.

## Web Dashboard

Path: `ads-dashboard/`

Purpose:

- Show campaign/ads plan tracking data for the team.
- Read summary data from Supabase.
- Deploy to Vercel.

Important areas:

- `app/components/`: reusable dashboard UI sections.
- `app/lib/`: Supabase API and formatting helpers.
- `app/types/`: shared TypeScript data shapes.
- `supabase/schema.sql`: database tables for dashboard tracking.

Rule:

- Dashboard should not own planner logic yet.
- It reads campaign summary and export history first.
- Planner migration to server happens only after desktop sync and dashboard tracking are stable.

## Current Data Flow

```text
Local Operations Tool
  -> imports Page posts and previews creative
  -> creates Planner flows and immutable review snapshots
  -> after approver + CSRF, publishes Meta assets as PAUSED only
  -> optionally creates Notion drafts / Facebook CSV fallback
  -> optionally syncs summaries and export logs to Supabase

Supabase
  -> stores ads_plans, ads_plan_items, ads_exports, and sync_logs

Web Dashboard
  -> reads Supabase and shows tracking view
```

## Future Data Flow

```text
Hosted Web App
  -> may own planner and validation after authentication is added
  -> writes Supabase
  -> exports Facebook CSV
  -> syncs overview to Notion

Desktop Tool
  -> remains admin/backup/local export
```
