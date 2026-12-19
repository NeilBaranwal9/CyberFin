# CyberFin V2 — AI Investigator Copilot Guide

CyberFin V2 uses the official **`google-genai`** Python SDK (`from google import genai`) in [`cyberfin/engine/copilot.py`](cyberfin/engine/copilot.py), with [`gemini_explainer.py`](gemini_explainer.py) preserved as a backwards-compatible facade.

## Operating Modes
1. **Live Gemini Mode:** Enabled when `GEMINI_API_KEY` is configured in `.env` (configurable model via `GEMINI_MODEL`, default `gemini-2.5-flash`). Uses HTTP timeouts and strict JSON prompting.
2. **Deterministic Grounded Fallback Mode:** Activates automatically whenever `GEMINI_API_KEY` is unset, invalid, or rate-limited. Produces the exact same structured JSON schema using only verified facts from the Evidence Packet.

## Strict Evidence Packet
Every account or ring brief is generated solely from a structured JSON Evidence Packet (`build_evidence_packet(...)`):
- Account KYC metadata (`account_id`, `holder_name`, `kyc_tier`, `onboarding_channel`, `home_city`, `account_age_days`, `declared_monthly_income`, `status`)
- 4-layer risk scores (`final_risk_score`, `rule_score`, `graph_score`, `ml_probability`, `decision`, `model_version`)
- Triggered deterministic AML rules
- Top-6 signed SHAP feature contributions
- Interleaved cyber-financial timeline
- Linked mule ring members & suspect registry (`I4C_REGISTRY` / `BANK_CONSORTIUM` / `INTERNAL_FRAUD`) matches

## Structured Output Fields
- `executive_summary`
- `detected_typology`
- `compromise_or_recruitment_vector`
- `recommended_actions`
- `victim_protection_guidance`
- `str_narrative` (draft GS1 narrative reused directly by the FIU-IND STR PDF generator)

## Where It Appears
- **Entity 360 Workbench (View 3):** Click **Generate AI Brief** on any dynamically selected high-risk account.
- **Mule Ring & Graph Explorer (View 4):** Click **Generate Ring AI Brief** for any detected cluster.
- **API:** `POST /api/v1/accounts/{account_id}/ai-brief` and `POST /api/v1/rings/{ring_id}/ai-brief`.
- **FIU-IND STR PDF:** Automatically embeds the cached AI brief (or generates a deterministic grounded brief immediately if none is cached).

## Configuration
Copy `.env.example` to `.env` and set:
```env
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-2.5-flash
```
Never commit `.env` or print any portion of `GEMINI_API_KEY` in logs or scripts.
