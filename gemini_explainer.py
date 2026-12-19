"""Gemini AI Explainer using the official google-genai SDK with deterministic offline fallback."""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types
    GENAI_SDK_AVAILABLE = True
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
    GENAI_SDK_AVAILABLE = False

load_dotenv()
logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
PLACEHOLDER_KEYS = {"", "your_api_key_here", "replace_me", "changeme"}


class GeminiExplainer:
    """Produces grounded AML/cyber-financial explanations via google-genai or deterministic fallback."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_ms: int = 15000,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        resolved_key = resolved_key.strip()
        self.model_name = (model_name or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
        self.timeout_ms = timeout_ms
        self.client: Any = None
        self.api_available = False

        if not GENAI_SDK_AVAILABLE:
            logger.info("google-genai SDK not installed; using deterministic fallback mode.")
            return

        if resolved_key and resolved_key.lower() not in PLACEHOLDER_KEYS:
            try:
                http_options = types.HttpOptions(timeout=self.timeout_ms)
                self.client = genai.Client(api_key=resolved_key, http_options=http_options)
                self.api_available = True
            except Exception as exc:
                logger.warning("Gemini client initialization failed (%s); using fallback mode.", type(exc).__name__)
                self.client = None
                self.api_available = False

    def _generate(self, prompt: str, json_mode: bool = False) -> Optional[str]:
        if not self.api_available or self.client is None or types is None:
            return None
        try:
            config = (
                types.GenerateContentConfig(response_mime_type="application/json")
                if json_mode
                else None
            )
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=config,
            )
            text = getattr(response, "text", None)
            return text.strip() if isinstance(text, str) and text.strip() else None
        except Exception as exc:
            logger.warning("Gemini request failed (%s); falling back to template.", type(exc).__name__)
            return None

    @staticmethod
    def _parse_json_response(raw_text: Optional[str]) -> Optional[Dict[str, Any]]:
        if not raw_text:
            return None
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").strip()
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()
        try:
            parsed = json.loads(cleaned)
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _risk_band_action(risk_score: float) -> tuple[str, str]:
        if risk_score >= 70:
            return "CRITICAL", "FREEZE account immediately, hold pending outbound transfers, and prepare an STR/SAR filing."
        if risk_score >= 50:
            return "HIGH", "Place account under manual review and monitor closely with step-up authentication."
        return "LOW", "Continue routine monitoring; no immediate restriction required."

    def _fallback_explanation(
        self,
        account_data: Dict[str, Any],
        cyber_flags: List[str],
        fin_flags: List[str],
        ring_data: Optional[Dict[str, Any]] = None,
    ) -> str:
        account_id = str(account_data.get("account_id", "Unknown"))
        risk_score = float(account_data.get("risk_score", 0))
        band, action = self._risk_band_action(risk_score)
        cyber_list = ", ".join(cyber_flags) if cyber_flags else "none observed"
        fin_list = ", ".join(fin_flags) if fin_flags else "none observed"

        lines = [
            f"**Account Analysis - {account_id}**",
            f"- **Risk Assessment:** {risk_score:.0f}/100 ({band} risk)",
            f"- **Cyber Signals:** {cyber_list}",
            f"- **Financial Signals:** {fin_list}",
        ]
        if ring_data:
            ring_size = int(ring_data.get("size", 0))
            bens = ring_data.get("shared_beneficiaries") or ring_data.get("beneficiaries") or []
            ben_str = ", ".join(str(b) for b in bens[:5]) if bens else "none listed"
            lines.append(f"- **Network Context:** Connected to a cluster of {ring_size} accounts sharing beneficiaries ({ben_str}).")
        lines.append(f"- **Recommended Action:** {action}")
        return "\n".join(lines)

    def explain_ring(
        self,
        ring_id: Any,
        ring_size: int,
        beneficiaries_str: str,
        risk_score: float,
    ) -> str:
        prompt = (
            "Analyze this money mule ring using only the provided facts and return JSON:\n"
            f"Ring ID: {ring_id}\n"
            f"Size: {ring_size} accounts\n"
            f"Shared Beneficiaries: {beneficiaries_str}\n"
            f"Risk Score: {risk_score}/100\n\n"
            'Return JSON with keys: "operation_summary", "coordination_pattern", '
            '"suspicion_reason", "recommended_action".'
        )
        data = self._parse_json_response(self._generate(prompt, json_mode=True))
        if data:
            return (
                f"**Ring {ring_id} Analysis ({ring_size} accounts, Risk {risk_score}/100)**\n"
                f"- **Operation:** {data.get('operation_summary', 'N/A')}\n"
                f"- **Coordination:** {data.get('coordination_pattern', 'N/A')}\n"
                f"- **Why Suspicious:** {data.get('suspicion_reason', 'N/A')}\n"
                f"- **Action:** {data.get('recommended_action', 'N/A')}"
            )

        band, action = self._risk_band_action(float(risk_score))
        ben_label = beneficiaries_str.strip() or "common counterparties"
        return (
            f"**Ring {ring_id} Analysis ({ring_size} accounts, Risk {risk_score}/100 - {band})**\n"
            f"- **Operation:** {ring_size} accounts exhibit coordinated routing toward shared beneficiaries ({ben_label}).\n"
            "- **Coordination:** Shared infrastructure and overlapping payout destinations indicate potential centralized control.\n"
            f"- **Why Suspicious:** Concentration of funds across {ring_size} accounts elevates structuring and layering exposure.\n"
            f"- **Action:** {action}"
        )

    def explain_mule_pattern(
        self,
        account_data: Dict[str, Any],
        cyber_flags: List[str],
        fin_flags: List[str],
        ring_data: Optional[Dict[str, Any]] = None,
    ) -> str:
        account_id = str(account_data.get("account_id", "Unknown"))
        risk_score = float(account_data.get("risk_score", 0))
        size = int(ring_data.get("size", 0)) if ring_data else 0

        prompt = (
            "Analyze this potential money mule account using only the provided facts:\n"
            f"Account ID: {account_id}\n"
            f"Risk Score: {risk_score}/100\n"
            f"Ring Size: {size}\n"
            f"Cyber Flags: {', '.join(cyber_flags) if cyber_flags else 'None'}\n"
            f"Financial Flags: {', '.join(fin_flags) if fin_flags else 'None'}\n\n"
            'Return JSON: {"analysis": "1 concise paragraph covering risk level, signals, and recommended action."}'
        )
        data = self._parse_json_response(self._generate(prompt, json_mode=True))
        if data and isinstance(data.get("analysis"), str) and data["analysis"].strip():
            band, action = self._risk_band_action(risk_score)
            return (
                f"**Account Analysis - {account_id} ({risk_score:.0f}/100 {band})**\n"
                f"- {data['analysis'].strip()}\n"
                f"- **Recommended Action:** {action}"
            )
        return self._fallback_explanation(account_data, cyber_flags, fin_flags, ring_data)

    def generate_victim_ad(self, account_id: str, risk_score: float) -> str:
        prompt = (
            "Generate a brief educational example of a deceptive job advertisement commonly used to recruit "
            f"unwitting money mules, for awareness training tied to case {account_id} (risk {risk_score}/100).\n"
            'Return JSON with keys: "platform", "ad_text", "promise", "reality".'
        )
        data = self._parse_json_response(self._generate(prompt, json_mode=True))
        if data:
            return (
                f"**Likely Recruitment Scenario for {account_id}**\n"
                f"- **Platform:** {data.get('platform', 'Messaging/Social Media')}\n"
                f"- **Sample Lure:** _{data.get('ad_text', 'N/A')}_\n"
                f"- **Promise:** {data.get('promise', 'Low-effort transfer commission')}\n"
                f"- **Reality:** {data.get('reality', 'Account used to layer illicit funds.')}"
            )
        return (
            f"**Likely Recruitment Scenario for {account_id} (Offline Template)**\n"
            "- **Platform:** Messaging apps / social job boards\n"
            "- **Sample Lure:** _\"Remote payment coordinator needed — receive transfers and forward balance daily for a small commission.\"_\n"
            "- **Promise:** Flexible work-from-home income with zero experience required.\n"
            "- **Reality:** Personal bank accounts are used to layer fraud proceeds, exposing the holder to freezes and legal liability."
        )

    def generate_sar_narrative(
        self,
        account_data: Dict[str, Any],
        cyber_flags: List[str],
        fin_flags: List[str],
    ) -> str:
        account_id = str(account_data.get("account_id", "Unknown"))
        risk_score = float(account_data.get("risk_score", 0))
        cyber_str = ", ".join(cyber_flags) if cyber_flags else "None"
        fin_str = ", ".join(fin_flags) if fin_flags else "None"

        prompt = (
            "Draft a concise Suspicious Activity Report (SAR/STR) narrative citing only the facts below:\n"
            f"Account: {account_id}\n"
            f"Risk Score: {risk_score}/100\n"
            f"Cyber Flags: {cyber_str}\n"
            f"Financial Flags: {fin_str}\n\n"
            'Return JSON with keys: "summary", "timeline", "red_flags", "recommendation".'
        )
        data = self._parse_json_response(self._generate(prompt, json_mode=True))
        if data:
            return (
                f"**SUSPICIOUS ACTIVITY REPORT - {account_id}**\n"
                f"- **SUMMARY:** {data.get('summary', 'N/A')}\n"
                f"- **TIMELINE:** {data.get('timeline', 'N/A')}\n"
                f"- **RED FLAGS:** {data.get('red_flags', 'N/A')}\n"
                f"- **RECOMMENDATION:** {data.get('recommendation', 'Escalate for compliance review.')}"
            )

        band, action = self._risk_band_action(risk_score)
        return (
            f"**SUSPICIOUS ACTIVITY REPORT - {account_id}**\n"
            f"- **SUMMARY:** Account {account_id} scored {risk_score:.0f}/100 ({band} risk) based on correlated cyber and financial indicators.\n"
            "- **TIMELINE:** Triggered flags were observed within the active monitoring lookback window.\n"
            f"- **RED FLAGS:** Cyber=[{cyber_str}] | Financial=[{fin_str}].\n"
            f"- **RECOMMENDATION:** {action}"
        )

    def suggest_investigation_steps(self, account_data: Dict[str, Any], flags: List[str]) -> str:
        account_id = str(account_data.get("account_id", "Unknown"))
        flags_str = ", ".join(flags) if flags else "None"
        prompt = (
            f"Suggest 3 concise bullet-point AML investigation steps for account {account_id} "
            f"exhibiting these flags: {flags_str}."
        )
        text = self._generate(prompt, json_mode=False)
        if text:
            return text
        return (
            f"- Verify recent KYC, device fingerprints, and IP geolocation anomalies for {account_id}.\n"
            "- Trace downstream beneficiaries and check for shared accounts, devices, or IPs.\n"
            f"- Preserve evidence log for flagged indicators ({flags_str}) and document escalation decision."
        )

    def explain_prevention_tips(self, topic: str) -> str:
        prompt = f"Provide 3 concise, actionable prevention tips regarding '{topic}'. Use bullet points."
        text = self._generate(prompt, json_mode=False)
        if text:
            return text
        return (
            "- Never share banking credentials, OTPs, or UPI PINs with third parties or remote-access tools.\n"
            "- Reject unsolicited job offers requesting that you receive and forward payments through a personal account.\n"
            "- Enable real-time transaction alerts, strong MFA, and immediately report unauthorized beneficiaries."
        )

    def generate_grounded_brief(
        self,
        account_kyc: Dict[str, Any],
        assessment: Dict[str, Any],
        timeline: Optional[List[Dict[str, Any]]] = None,
        ring_members: Optional[List[str]] = None,
        registry_hits: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Delegate structured STR/investigation brief generation to Phase 3 EvidenceGroundedCopilot."""
        from cyberfin.engine.copilot import EvidenceGroundedCopilot, build_evidence_packet

        packet = build_evidence_packet(
            account_kyc=account_kyc,
            assessment=assessment,
            timeline=timeline,
            ring_members=ring_members,
            registry_hits=registry_hits,
        )
        copilot = EvidenceGroundedCopilot(api_key="" if not self.api_available else None, model_name=self.model_name)
        return copilot.generate_brief(packet)
