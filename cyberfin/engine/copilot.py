"""Layer 4: Evidence-grounded Gemini AI Investigator with strict JSON Evidence Packet."""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
    GENAI_AVAILABLE = False

load_dotenv()
logger = logging.getLogger(__name__)

REQUIRED_BRIEF_KEYS = (
    "executive_summary",
    "detected_typology",
    "compromise_or_recruitment_vector",
    "recommended_actions",
    "victim_protection_guidance",
    "str_narrative",
)
PLACEHOLDER_KEYS = {"", "your_api_key_here", "replace_me", "changeme"}


def build_evidence_packet(
    account_kyc: Dict[str, Any],
    assessment: Dict[str, Any],
    timeline: Optional[List[Dict[str, Any]]] = None,
    ring_members: Optional[List[str]] = None,
    registry_hits: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Assemble strict ground-truth facts packet — AI must cite only values present here."""
    return {
        "account_id": str(account_kyc.get("account_id", assessment.get("entity_id", "UNKNOWN"))),
        "kyc": {
            "holder_name": account_kyc.get("holder_name", "Unknown"),
            "kyc_tier": account_kyc.get("kyc_tier", "Unknown"),
            "onboarding_channel": account_kyc.get("onboarding_channel", "Unknown"),
            "home_city": account_kyc.get("home_city", "Unknown"),
            "account_age_days": account_kyc.get("account_age_days", 0),
            "declared_monthly_income": account_kyc.get("declared_monthly_income", 0.0),
            "status": account_kyc.get("status", "ACTIVE"),
        },
        "risk_scores": {
            "final_risk_score": assessment.get("final_risk_score", 0.0),
            "rule_score": assessment.get("rule_score", 0.0),
            "graph_score": assessment.get("graph_score", 0.0),
            "ml_probability": assessment.get("ml_probability", 0.0),
            "decision": assessment.get("decision", "ALLOW"),
            "model_version": assessment.get("model_version", "unknown"),
        },
        "triggered_rules": assessment.get("triggered_rules", []),
        "top_shap_contributions": assessment.get("shap_contributions", [])[:6],
        "interleaved_timeline": (timeline or [])[-12:],
        "ring_members": (ring_members or [])[:25],
        "suspect_registry_hits": registry_hits or [],
    }


def _infer_typology_from_evidence(packet: Dict[str, Any]) -> str:
    rule_ids = {r.get("rule_id", "") for r in packet.get("triggered_rules", [])}
    if "R01_RAT_ACTIVE" in rule_ids or "R02_IMPOSSIBLE_TRAVEL" in rule_ids:
        return "RAT Account Takeover (Cyber-Enabled Mule)"
    if "R13_CIRCULAR_LAYERING" in rule_ids:
        return "Circular Layering Wash Loop"
    if "R09_SHARED_DEVICE_FARM" in rule_ids or "R11_SUSPECT_REGISTRY_HIT" in rule_ids:
        return "Shared-Infrastructure Mule Farm"
    if "R05_DORMANT_PASS_THROUGH" in rule_ids:
        return "Dormant Activation / Rapid Pass-Through"
    if "R06_STRUCTURING_NEAR_50K" in rule_ids:
        return "Smurfing / Structuring Funnel"
    if packet["risk_scores"]["final_risk_score"] >= 50:
        return "Elevated Multi-Signal AML Anomaly"
    return "Low-Risk / No Confirmed Mule Typology"


def _deterministic_brief(packet: Dict[str, Any]) -> Dict[str, Any]:
    aid = packet["account_id"]
    scores = packet["risk_scores"]
    kyc = packet["kyc"]
    rules = packet["triggered_rules"]
    shaps = packet["top_shap_contributions"]
    ring_members = packet["ring_members"]
    reg_hits = packet["suspect_registry_hits"]
    typology = _infer_typology_from_evidence(packet)

    rule_summary = ", ".join(r["rule_id"] for r in rules) if rules else "none"
    shap_summary = (
        ", ".join(f"{s['feature']}={s['raw_value']} (SHAP {s['shap_value']:+.3f})" for s in shaps[:4])
        if shaps
        else "no model contributions supplied"
    )
    reg_text = (
        "; ".join(f"{h.get('source')}:{h.get('entity_type')}={h.get('entity_value')}" for h in reg_hits[:3])
        if reg_hits
        else "no registry matches"
    )
    ring_text = f"{len(ring_members)} connected accounts" if ring_members else "no linked ring cluster"

    if scores["final_risk_score"] >= 75:
        actions = [
            f"Freeze account {aid} immediately pending AML investigation.",
            "Hold outbound IMPS/UPI/NEFT transfers and preserve device/IP session logs.",
            "File FIU-IND STR / FinCEN SAR referencing attached evidence packet and linked entities.",
        ]
    elif scores["final_risk_score"] >= 45:
        actions = [
            f"Enforce step-up authentication and manual review on {aid}.",
            "Verify recent beneficiaries and device/IP ownership with the account holder.",
            "Monitor next 48 hours of inflow/outflow velocity.",
        ]
    else:
        actions = [
            f"Maintain routine monitoring for {aid}.",
            "No immediate freeze or STR escalation required based on current evidence.",
        ]

    vector = (
        f"Signals ({rule_summary}) combined with {reg_text} and {ring_text} indicate "
        f"{'potential device compromise or remote-access takeover' if 'RAT' in typology else 'coordinated recruitment or account reuse'}."
    )
    str_narrative = (
        f"Subject account {aid} (KYC: {kyc['kyc_tier']}, channel: {kyc['onboarding_channel']}, "
        f"home city: {kyc['home_city']}, age: {kyc['account_age_days']}d) received a composite risk score of "
        f"{scores['final_risk_score']:.2f}/100 (decision: {scores['decision']}; rule={scores['rule_score']:.1f}, "
        f"graph={scores['graph_score']:.1f}, calibrated_ml={scores['ml_probability']:.3f}). "
        f"Triggered rules: {rule_summary}. Key SHAP drivers: {shap_summary}. "
        f"Suspect registry checks: {reg_text}. Network linkage: {ring_text}. "
        f"Assessment typology: {typology}."
    )

    return {
        "executive_summary": (
            f"Account {aid} scored {scores['final_risk_score']:.2f}/100 ({scores['decision']}) — "
            f"classified as {typology} with {len(rules)} triggered rules and {ring_text}."
        ),
        "detected_typology": typology,
        "compromise_or_recruitment_vector": vector,
        "recommended_actions": actions,
        "victim_protection_guidance": (
            "Advise account holder not to share OTPs/UPI PINs, uninstall remote-access apps, "
            "rotate banking credentials from a trusted device, and report fraudulent recruiters to cybercrime.gov.in (1930)."
        ),
        "str_narrative": str_narrative,
        "mode": "deterministic_fallback",
    }


class EvidenceGroundedCopilot:
    """Generates structured AML investigation briefs strictly grounded in an Evidence Packet."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_ms: int = 15000,
    ) -> None:
        raw_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        resolved = raw_key.strip()
        self.model_name = (model_name or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
        self.client: Any = None
        self.api_available = False

        if GENAI_AVAILABLE and resolved and resolved.lower() not in PLACEHOLDER_KEYS:
            try:
                self.client = genai.Client(api_key=resolved, http_options=types.HttpOptions(timeout=timeout_ms))
                self.api_available = True
            except Exception as exc:
                logger.warning("Copilot client init failed (%s); using deterministic fallback.", type(exc).__name__)

    def generate_brief(self, evidence_packet: Dict[str, Any]) -> Dict[str, Any]:
        """Return grounded investigation brief matching REQUIRED_BRIEF_KEYS."""
        if not self.api_available or self.client is None or types is None:
            return _deterministic_brief(evidence_packet)

        prompt = (
            "You are an AML & Cyber-Financial Fraud Investigator. "
            "Using ONLY facts explicitly present in the JSON Evidence Packet below (do NOT invent "
            "transactions, IPs, names, dates, or amounts), produce a JSON object with exact keys:\n"
            '"executive_summary" (string), "detected_typology" (string), '
            '"compromise_or_recruitment_vector" (string), "recommended_actions" (list of strings), '
            '"victim_protection_guidance" (string), "str_narrative" (string).\n\n'
            f"EVIDENCE_PACKET:\n{json.dumps(evidence_packet, indent=2)}"
        )
        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            parsed = json.loads((response.text or "").strip())
            if isinstance(parsed, dict) and all(k in parsed for k in REQUIRED_BRIEF_KEYS):
                parsed["mode"] = f"google-genai:{self.model_name}"
                return parsed
        except Exception as exc:
            logger.warning("Copilot live generation failed (%s); returning deterministic brief.", type(exc).__name__)

        return _deterministic_brief(evidence_packet)
