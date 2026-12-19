"""Layer 1: Deterministic, weighted AML & Cyber-Financial detection rules."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

AML_RULES: List[Dict[str, Any]] = [
    {"rule_id": "R01_RAT_ACTIVE", "name": "Active RAT / Screen-Share Session", "severity": "CRITICAL", "weight": 30.0},
    {"rule_id": "R02_IMPOSSIBLE_TRAVEL", "name": "Impossible Travel Velocity (>800 km/h)", "severity": "CRITICAL", "weight": 25.0},
    {"rule_id": "R03_ROOTED_EMULATOR", "name": "Rooted Device or Emulator", "severity": "HIGH", "weight": 18.0},
    {"rule_id": "R04_NEW_BEN_RAPID_DRAIN", "name": "New Beneficiary Followed by Rapid Drain", "severity": "HIGH", "weight": 22.0},
    {"rule_id": "R05_DORMANT_PASS_THROUGH", "name": "Dormant Activation & Rapid Pass-Through", "severity": "CRITICAL", "weight": 28.0},
    {"rule_id": "R06_STRUCTURING_NEAR_50K", "name": "Structuring Below INR 50k Reporting Threshold", "severity": "HIGH", "weight": 22.0},
    {"rule_id": "R07_HIGH_FAN_IN_24H", "name": "High 24h Fan-In Velocity", "severity": "MEDIUM", "weight": 24.0},
    {"rule_id": "R08_VPN_OR_TOR_ACTIVE", "name": "VPN / Tor Anonymization Active", "severity": "MEDIUM", "weight": 22.0},
    {"rule_id": "R09_SHARED_DEVICE_FARM", "name": "Shared Device Infrastructure Cluster", "severity": "CRITICAL", "weight": 26.0},
    {"rule_id": "R10_SHARED_PROXY_IP", "name": "Shared IP Proxy Activity (24h)", "severity": "HIGH", "weight": 18.0},
    {"rule_id": "R11_SUSPECT_REGISTRY_HIT", "name": "I4C / Consortium Suspect Registry Hit", "severity": "CRITICAL", "weight": 35.0},
    {"rule_id": "R12_INCOME_SPIKE_RATIO", "name": "Transaction Spike vs Declared Income", "severity": "HIGH", "weight": 20.0},
    {"rule_id": "R13_CIRCULAR_LAYERING", "name": "Circular Layering Wash Loop (3-6 Hops)", "severity": "CRITICAL", "weight": 30.0},
]

_RULE_MAP = {r["rule_id"]: r for r in AML_RULES}


def _hit(rule_id: str, evidence: str) -> Dict[str, Any]:
    meta = _RULE_MAP[rule_id]
    return {
        "rule_id": meta["rule_id"],
        "name": meta["name"],
        "severity": meta["severity"],
        "weight": meta["weight"],
        "evidence": evidence,
    }


def evaluate_rules(
    features: Dict[str, float],
    in_cycle: bool = False,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Evaluate all 13 deterministic rules and return (capped_score_0_100, triggered_rules)."""
    hits: List[Dict[str, Any]] = []

    if features.get("rat_active_30m", 0.0) >= 1.0:
        hits.append(_hit("R01_RAT_ACTIVE", "RAT_SESSION_ACTIVE observed within past 30 minutes"))

    travel = features.get("impossible_travel_kmh", 0.0)
    if travel > 800.0:
        hits.append(_hit("R02_IMPOSSIBLE_TRAVEL", f"Login jump speed {travel:,.0f} km/h (>800 km/h)"))

    if features.get("rooted_or_emulator_flag", 0.0) >= 1.0:
        hits.append(_hit("R03_ROOTED_EMULATOR", "Rooted device, emulator, or RAT overlay fingerprint detected"))

    mins_nb = features.get("mins_since_new_beneficiary", 9999.0)
    out_1h = features.get("outflow_1h", 0.0)
    if mins_nb <= 15.0 and out_1h >= 25000.0:
        hits.append(_hit("R04_NEW_BEN_RAPID_DRAIN", f"New beneficiary {mins_nb:.1f}m ago with INR {out_1h:,.0f} outflow/1h"))

    ptr = features.get("pass_through_ratio_1h", 0.0)
    if features.get("dormancy_break_flag", 0.0) >= 1.0 or (ptr >= 0.85 and features.get("inflow_1h", 0.0) >= 40000.0):
        hits.append(_hit("R05_DORMANT_PASS_THROUGH", f"Dormancy break={int(features.get('dormancy_break_flag', 0))}, pass_through_1h={ptr:.2f}"))

    near_50k = features.get("near_threshold_50k_count_24h", 0.0)
    if near_50k >= 2.0:
        hits.append(_hit("R06_STRUCTURING_NEAR_50K", f"{int(near_50k)} transfers in INR 45k-49.8k band (24h)"))

    fan_in = features.get("fan_in_24h", 0.0)
    if fan_in >= 3.0:
        hits.append(_hit("R07_HIGH_FAN_IN_24H", f"{int(fan_in)} unique senders in 24h"))

    if features.get("vpn_tor_active_30m", 0.0) >= 1.0:
        hits.append(_hit("R08_VPN_OR_TOR_ACTIVE", "VPN/Tor login detected within past 30 minutes"))

    dev_share = features.get("accounts_sharing_device", 1.0)
    if dev_share >= 3.0:
        hits.append(_hit("R09_SHARED_DEVICE_FARM", f"{int(dev_share)} accounts share device fingerprint"))

    ip_share = features.get("accounts_sharing_ip_24h", 1.0)
    if ip_share >= 3.0:
        hits.append(_hit("R10_SHARED_PROXY_IP", f"{int(ip_share)} accounts logged in from same IP (24h)"))

    if features.get("suspect_registry_hit_flag", 0.0) >= 1.0:
        hits.append(_hit("R11_SUSPECT_REGISTRY_HIT", "Matched I4C, bank consortium, or internal fraud registry"))

    income_ratio = features.get("amount_to_income_ratio", 0.0)
    if income_ratio >= 2.5:
        hits.append(_hit("R12_INCOME_SPIKE_RATIO", f"Transaction amount is {income_ratio:.2f}x declared monthly income"))

    if in_cycle or features.get("cycle_participation_flag", 0.0) >= 1.0:
        hits.append(_hit("R13_CIRCULAR_LAYERING", "Account participates in a rapid 3-to-6-hop circular transfer loop"))

    score = min(100.0, sum(h["weight"] for h in hits))
    return round(float(score), 2), hits
