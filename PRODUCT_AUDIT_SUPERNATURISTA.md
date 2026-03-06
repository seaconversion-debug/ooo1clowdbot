# Product Audit and Commercial Hardening (Super Naturista Context)

Updated: 2026-02-22

## 1) Executive summary

The MVP is now beyond a pure content tool and is moving into a sellable SaaS product:

- client accounts and project workspaces exist,
- role-based control is implemented (`owner`, `manager`, `read_only`),
- project-level content generation is integrated,
- sales dashboard tracks ROI-style metrics,
- onboarding wizard guides first-value activation,
- plan/limit guardrails are in place for monetization.

This is a solid base for a revenue product.

---

## 2) What was audited

The audit covered:

1. Product architecture (account/project/workspace separation)
2. Revenue readiness (plans, quotas, upgrade path)
3. Operational reliability (queue, DLQ, retries, idempotency)
4. Activation UX (onboarding and first-value flow)
5. Measurement quality (sales/ROI visibility)
6. Fit for retail wellness e-commerce style businesses (Super Naturista-like model)

---

## 3) Corrections and hardening applied in code

## A. Monetization foundation

- Added subscription model with plans:
  - `starter` (3 projects / 30 generations monthly)
  - `pro` (15 / 250)
  - `agency` (100 / 2000)
- Auto-creates starter subscription on account creation.
- Enforced limits:
  - project creation limit by plan
  - monthly generation quota by plan
- Added plan update endpoint (billing simulation):
  - `POST /app/billing/update`

## B. Product experience

- Dashboard now includes:
  - onboarding status (1-2-3 progress)
  - plan and quota usage
  - portfolio sales metrics
- Project workspace now includes:
  - recent generation runs history
  - role-aware editing controls
  - sales metrics entry and KPI summaries

## C. Activation flow

- Added onboarding wizard with progress:
  - `GET /app/onboarding`
  - `POST /app/onboarding/create-starter`
- Steps are tracked automatically:
  1) first project
  2) first generation
  3) first sales metric

---

## 4) Fit for Super Naturista-like e-commerce

Given public context (high-SKU wellness catalog, omnichannel retail + e-commerce):

Recommended message architecture:

1. Educational short-form for category trust (ingredients, use cases)
2. Product proof and customer stories
3. Conversion content tied to offer pages, bundles, and campaigns

Recommended ROI layer for this context:

- campaign-level tracking by category:
  - vitamins/minerals
  - sports nutrition
  - beauty/cosmetics
  - weight-management
- per-campaign funnel:
  - impressions -> clicks -> leads -> sales -> repeat purchase

---

## 5) Remaining gaps before "ideal" production state

1. Real payment provider integration (currently billing simulation)
2. Multi-tenant API keys / SSO / stronger auth policy
3. Attribution ingestion from ad platforms (Meta/TikTok/Google) and store data
4. Campaign planner for seasonal offers and inventory-aware publishing
5. Executive dashboard by margin contribution (not only revenue/cost)

---

## 6) 30/60/90 plan to maximize revenue

## Next 30 days

- Connect one payment rail
- Add campaign tags to all generated assets
- Launch one vertical template pack (e.g., "Supplements retail")

## Next 60 days

- Integrate paid traffic and store conversion ingestion
- Automate reallocation rules (boost high-ROAS campaign variants)
- Add weekly performance digest per workspace

## Next 90 days

- Add cohort/retention dashboard
- Introduce upsell playbooks and automated winback content
- Add role-scoped approvals for enterprise clients

---

## 7) Success metrics

Track these weekly:

1. Activation rate: registration -> first project -> first generation
2. Time-to-first-value (minutes to first useful output)
3. Paid conversion rate by plan
4. Net revenue retention (upgrade/downgrade/churn)
5. Cost per qualified lead and contribution margin by campaign
