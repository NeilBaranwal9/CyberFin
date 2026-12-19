"""Human-readable domain formatters for CyberFin V2 Obsidian Intelligence Terminal.

Eliminates raw snake_case identifiers, rule codes, and raw JSON dicts from
analyst-facing UI surfaces.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

IST = timezone(timedelta(hours=5, minutes=30))

FEATURE_LABELS: Dict[str, str] = {
    "inflow_1h": "1h Inflow Volume",
    "outflow_1h": "1h Outflow Volume",
    "tx_count_1h": "1h Transfer Count",
    "tx_count_24h": "24h Transfer Count",
    "pass_through_ratio_1h": "1h Pass-Through Ratio",
    "fan_in_24h": "24h Unique Senders",
    "fan_out_24h": "24h Unique Receivers",
    "amount_to_income_ratio": "Outflow / Income Ratio",
    "near_threshold_50k_count_24h": "Sub-₹50k Transfers (24h)",
    "dormancy_break_flag": "Dormant Reactivation",
    "impossible_travel_kmh": "Login Travel Speed (km/h)",
    "rat_active_30m": "Active RAT Session (30m)",
    "vpn_tor_active_30m": "VPN / Tor Session (30m)",
    "rooted_or_emulator_flag": "Rooted or Emulator Device",
    "mins_since_new_beneficiary": "Mins Since New Beneficiary",
    "failed_logins_1h": "1h Failed Logins",
    "accounts_sharing_device": "Accounts Sharing Device",
    "accounts_sharing_ip_24h": "Accounts Sharing IP (24h)",
    "hotspot_pin_risk": "Hotspot PIN Risk",
    "suspect_registry_hit_flag": "I4C Registry Match",
    "account_age_days": "Account Age (Days)",
    "is_full_kyc": "Full KYC Verified",
    "pagerank": "Network PageRank",
    "betweenness_centrality": "Bridge Centrality",
    "in_out_degree_ratio": "In / Out Degree Ratio",
    "shared_device_cluster_size": "Device Cluster Size",
    "min_hops_to_suspect_or_frozen": "Hops to Suspect Node",
    "cycle_participation_flag": "Wash-Loop Participation",
}

RULE_LABELS: Dict[str, str] = {
    "R01_RAT_ACTIVE": "Active RAT Session",
    "R02_IMPOSSIBLE_TRAVEL": "Impossible Travel",
    "R03_ROOTED_EMULATOR": "Rooted / Emulator Device",
    "R04_NEW_BEN_RAPID_DRAIN": "New Beneficiary Drain",
    "R05_DORMANT_PASS_THROUGH": "Dormant Rapid Pass-Through",
    "R06_STRUCTURING_NEAR_50K": "Sub-₹50k Structuring",
    "R07_HIGH_FAN_IN_24H": "High 24h Fan-In",
    "R08_VPN_OR_TOR_ACTIVE": "VPN / Tor Active",
    "R09_SHARED_DEVICE_FARM": "Shared Device Farm",
    "R10_SHARED_PROXY_IP": "Shared Proxy IP",
    "R11_SUSPECT_REGISTRY_HIT": "I4C Registry Hit",
    "R12_INCOME_SPIKE_RATIO": "Income Spike Ratio",
    "R13_CIRCULAR_LAYERING": "Circular Wash Loop",
}

TYPOLOGY_LABELS: Dict[str, str] = {
    "DORMANT_PASSTHROUGH": "Dormant Pass-Through",
    "dormant_passthrough": "Dormant Pass-Through",
    "SMURFING_FUNNEL": "Smurfing Funnel",
    "smurfing_funnel": "Smurfing Funnel",
    "RAT_ACCOUNT_TAKEOVER": "RAT Account Takeover",
    "rat_ato": "RAT Account Takeover",
    "CIRCULAR_LAYERING": "Circular Wash Loop",
    "circular_layering": "Circular Wash Loop",
    "SHARED_INFRA_MULE_FARM": "Shared-Infra Mule Farm",
    "mule_farm": "Shared-Infra Mule Farm",
    "HARD_NEGATIVE_MERCHANT": "Benign Merchant (Hard Neg)",
    "HARD_NEGATIVE_TRAVELER": "Frequent Traveler (Hard Neg)",
    "BENIGN": "Benign Account",
    "LIVE_INJECTED": "Simulated Live Scenario",
    "LIVE_UNKNOWN": "Unclassified Live Entity",
}

EVENT_LABELS: Dict[str, str] = {
    "RAT_SESSION_ACTIVE": "RAT Session Active",
    "VPN_TOR_LOGIN": "VPN / Tor Login",
    "SIM_SWAP": "SIM Swap Alert",
    "NEW_BENEFICIARY": "New Beneficiary Added",
    "PASSWORD_RESET": "Password Reset",
    "LOGIN_SUCCESS": "Sign-In Success",
    "LOGIN_FAILED": "Sign-In Failed",
}

DETECTION_METHOD_LABELS: Dict[str, str] = {
    "CIRCULAR_LAYERING_LOUVAIN": "Circular Wash Loop (Louvain)",
    "LOUVAIN_SHARED_INFRA": "Shared Infrastructure (Louvain)",
    "SHARED_DEVICE_COMPONENT": "Shared Device Cluster",
}

KYC_LABELS: Dict[str, str] = {
    "FULL_KYC": "Full KYC",
    "EKYC_VIDEO": "Video eKYC",
    "MIN_KYC": "Minimum KYC",
    "BASIC_KYC": "Basic KYC",
    "CLUSTER": "Cluster Entity",
}

CHANNEL_LABELS: Dict[str, str] = {
    "MOBILE_APP": "Mobile App",
    "AGENT_ASSISTED": "Agent Assisted",
    "WEB_PORTAL": "Web Portal",
    "BRANCH": "Branch",
}

STATUS_LABELS: Dict[str, str] = {
    "ACTIVE": "Active",
    "FROZEN": "Frozen",
    "UNDER_REVIEW": "Under Review",
    "OPEN": "Open",
    "IN_REVIEW": "In Review",
    "ESCALATED": "Escalated",
    "CONFIRMED_MULE": "Confirmed Mule",
    "FALSE_POSITIVE": "False Positive",
    "CLOSED": "Closed",
    "ALLOW": "Allow",
    "CHALLENGE": "Challenge",
    "HOLD": "Hold",
    "BLOCK": "Block",
    "ALERT": "Alert",
    "WATCH": "Watch",
    "OBSERVED": "Observed",
}

ACTION_LABELS: Dict[str, str] = {
    "ACCOUNT_FROZEN": "Account Frozen",
    "ACCOUNT_UNFROZEN": "Account Unfrozen",
    "CASE_UPDATED": "Case Updated",
    "SAR_GENERATED": "STR PDF Generated",
    "MODEL_RETRAINED": "Model Retrained",
    "ATTACK_INJECTED": "Scenario Injected",
    "AI_BRIEF_GENERATED": "AI Brief Generated",
    "RING_AI_BRIEF_GENERATED": "Ring Brief Generated",
    "PHASE3_PIPELINE_COMPLETE": "Pipeline Scored",
    "SIMULATOR_SEED_COMPLETE": "Ecosystem Seeded",
}

REGISTRY_SOURCE_LABELS: Dict[str, str] = {
    "I4C_REGISTRY": "I4C Suspect Registry",
    "INTERNAL_FRAUD": "Internal Fraud List",
    "BANK_CONSORTIUM": "Bank Consortium Feed",
}


def _title_fallback(raw: str) -> str:
    cleaned = str(raw or "").replace("::", " ").replace("_", " ").strip()
    return " ".join(w.upper() if w.upper() in {"IP", "ID", "KYC", "RAT", "VPN", "UPI", "IMPS", "NEFT", "RTGS", "AML", "STR", "SAR", "I4C", "PIN", "SIM"} else w.capitalize() for w in cleaned.split())


def format_feature_name(name: str) -> str:
    return FEATURE_LABELS.get(str(name), _title_fallback(str(name)))


def format_rule_name(rule_id: str) -> str:
    key = str(rule_id or "")
    if key in RULE_LABELS:
        return RULE_LABELS[key]
    parts = key.split("_", 1)
    if len(parts) == 2 and parts[0].startswith("R") and parts[0][1:].isdigit():
        return _title_fallback(parts[1])
    return _title_fallback(key)


def format_typology(raw: str) -> str:
    return TYPOLOGY_LABELS.get(str(raw), _title_fallback(str(raw)))


def format_event_type(raw: str) -> str:
    return EVENT_LABELS.get(str(raw), _title_fallback(str(raw)))


def format_detection_method(raw: str) -> str:
    return DETECTION_METHOD_LABELS.get(str(raw), _title_fallback(str(raw)))


def format_detection_method_short(raw: str) -> str:
    up = str(raw or "").upper()
    if "CIRCULAR" in up:
        return "Wash Loop"
    if "SHARED" in up or "LOUVAIN" in up:
        return "Shared Infra"
    return _title_fallback(up)


def format_kyc(raw: str) -> str:
    return KYC_LABELS.get(str(raw), _title_fallback(str(raw)))


def format_channel(raw: str) -> str:
    return CHANNEL_LABELS.get(str(raw), _title_fallback(str(raw)))


def format_status(raw: str) -> str:
    return STATUS_LABELS.get(str(raw).upper(), _title_fallback(str(raw)))


def format_action(raw: str) -> str:
    return ACTION_LABELS.get(str(raw).upper(), _title_fallback(str(raw)))


def format_registry_source(raw: str) -> str:
    return REGISTRY_SOURCE_LABELS.get(str(raw).upper(), _title_fallback(str(raw)))


def format_signal_list(raw_signals: str) -> str:
    """Convert comma-separated rule IDs or event codes into readable domain copy."""
    text = str(raw_signals or "").strip()
    if not text or text == "—":
        return "None"
    overrides = {**RULE_LABELS, **EVENT_LABELS, "VPN/TOR": "VPN / Tor"}
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return " · ".join(overrides.get(p, _title_fallback(p)) for p in parts)


def format_feature_value(feature: str, value: Any) -> str:
    """Format a raw SHAP feature value with clean units."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if feature in {"inflow_1h", "outflow_1h"}:
        return format_inr_compact(v)
    if feature.endswith("_flag") or feature in {"rat_active_30m", "vpn_tor_active_30m", "is_full_kyc"}:
        return "Yes" if v >= 0.5 else "No"
    if feature == "amount_to_income_ratio":
        return f"{v:.2f}×"
    if feature == "pass_through_ratio_1h":
        return f"{v * 100:.0f}%"
    if feature == "impossible_travel_kmh":
        return f"{v:,.0f} km/h"
    if feature == "mins_since_new_beneficiary":
        return "None" if v >= 9000 else f"{v:.0f}m"
    if feature in {"pagerank", "betweenness_centrality"}:
        return f"{v:.4f}"
    if feature in {"tx_count_1h", "tx_count_24h", "fan_in_24h", "fan_out_24h", "near_threshold_50k_count_24h", "failed_logins_1h", "accounts_sharing_device", "accounts_sharing_ip_24h", "account_age_days", "shared_device_cluster_size", "min_hops_to_suspect_or_frozen"}:
        return f"{int(round(v))}"
    return f"{v:.2f}"


def format_inr(amount: float, *, decimals: int = 0) -> str:
    """Format INR using standard Indian lakh/crore grouping (e.g., ₹12,34,567)."""
    val = float(amount or 0.0)
    sign = "-" if val < 0 else ""
    fmt = f"{abs(val):.{decimals}f}"
    if "." in fmt:
        whole, frac = fmt.split(".")
        frac_part = "." + frac
    else:
        whole, frac_part = fmt, ""
    if len(whole) > 3:
        last3, rest = whole[-3:], whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        whole = ",".join(reversed(groups)) + "," + last3
    return f"{sign}₹{whole}{frac_part}"


def format_inr_compact(amount: float) -> str:
    """Compact Indian currency label for tight KPIs (K / L / Cr)."""
    raw = float(amount or 0.0)
    val = abs(raw)
    sign = "-" if raw < 0 else ""
    if val >= 1e7:
        return f"{sign}₹{val / 1e7:.2f} Cr"
    if val >= 1e5:
        return f"{sign}₹{val / 1e5:.2f} L"
    if val >= 1e3:
        return f"{sign}₹{val / 1e3:.1f} K"
    return f"{sign}₹{val:,.0f}"


def format_dual_ts(raw_ts: Optional[str]) -> str:
    """Format ISO timestamp into compact tabular UTC / IST string."""
    if not raw_ts:
        return "—"
    try:
        dt = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        utc_s = dt.astimezone(timezone.utc).strftime("%d %b %H:%M UTC")
        ist_s = dt.astimezone(IST).strftime("%H:%M IST")
        return f"{utc_s} · {ist_s}"
    except ValueError:
        return str(raw_ts)[:19]


def _parse_utc(raw_iso: str) -> datetime:
    dt = datetime.fromisoformat(str(raw_iso).replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _format_duration_secs(secs: int) -> str:
    if secs < 60:
        return f"+{secs}s"
    if secs < 3600:
        m, s = divmod(secs, 60)
        return f"+{m}m {s:02d}s" if s else f"+{m}m"
    if secs < 86400:
        h, rem = divmod(secs, 3600)
        m = rem // 60
        return f"+{h}h {m:02d}m" if m else f"+{h}h"
    return f"+{secs // 86400}d"


def format_time_delta(prev_iso: Optional[str], curr_iso: Optional[str]) -> str:
    """Return human elapsed delta between two chronological timestamps."""
    if not prev_iso or not curr_iso:
        return ""
    try:
        secs = int(abs((_parse_utc(curr_iso) - _parse_utc(prev_iso)).total_seconds()))
    except ValueError:
        return ""
    return _format_duration_secs(secs)


def _coerce_audit_dict(details: Any) -> Optional[Dict[str, Any]]:
    data = details
    if isinstance(details, str):
        try:
            data = json.loads(details)
        except ValueError:
            data = {}
    return data if isinstance(data, dict) else None


def _summarize_case_updated(target_id: str, data: Dict[str, Any]) -> str:
    old_s = format_status(data.get("old_status") or "New")
    new_s = format_status(data.get("new_status") or "")
    acct = data.get("account_id") or target_id
    return f"Transitioned {acct}: {old_s} -> {new_s}" if new_s else f"Updated case notes for {acct}"


_AUDIT_FORMATTERS = {
    "ACCOUNT_FROZEN": lambda tid, d: f"Froze {tid} — {d.get('reason') or 'Compliance hold'}",
    "ACCOUNT_UNFROZEN": lambda tid, d: f"Unfroze {tid} — {d.get('reason') or 'Review cleared'}",
    "CASE_UPDATED": _summarize_case_updated,
    "SAR_GENERATED": lambda _tid, d: f"Exported FIU-IND STR ({d.get('str_reference_id') or 'STR'}, {float(d.get('bytes') or 0) / 1024.0:.1f} KB)",
    "MODEL_RETRAINED": lambda _tid, d: f"Retrained with {d.get('feedback_count', 0)} analyst labels — Test PR-AUC {float(d.get('pr_auc') or 0.0):.4f}",
    "ATTACK_INJECTED": lambda _tid, d: f"Simulated {format_typology(str(d.get('typology') or ''))} ({int(d.get('events_processed') or 0)} events, peak risk {float(d.get('max_risk_score') or 0.0):.1f})",
    "AI_BRIEF_GENERATED": lambda tid, d: f"Generated {str(d.get('mode') or 'grounded').capitalize()} investigation brief for {tid}",
    "RING_AI_BRIEF_GENERATED": lambda tid, d: f"Generated {str(d.get('mode') or 'grounded').capitalize()} investigation brief for {tid}",
    "PHASE3_PIPELINE_COMPLETE": lambda _tid, d: f"Scored {d.get('accounts_scored', 0)} accounts · {d.get('rings_detected', 0)} rings · {d.get('cases_opened', 0)} cases opened",
    "SIMULATOR_SEED_COMPLETE": lambda tid, d: f"Seeded synthetic ecosystem (seed {d.get('seed', tid.replace('SEED_', ''))})",
}


def format_audit_summary(action: str, target_id: str, details: Any) -> str:
    """Convert raw audit log JSON metadata into a crisp human-readable summary."""
    act = str(action or "").upper()
    data = _coerce_audit_dict(details)
    if data is None:
        return f"{format_action(act)} on {target_id}"
    formatter = _AUDIT_FORMATTERS.get(act)
    return formatter(target_id, data) if formatter else f"{format_action(act)} on {target_id}"
