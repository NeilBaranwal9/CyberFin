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


_RULE_CHECKS = (
    ("R01_RAT_ACTIVE", lambda f, _c: f.get("rat_active_30m", 0.0) >= 1.0, lambda _f: "RAT_SESSION_ACTIVE observed within past 30 minutes"),
    ("R02_IMPOSSIBLE_TRAVEL", lambda f, _c: f.get("impossible_travel_kmh", 0.0) > 800.0, lambda f: f"Login jump speed {f.get('impossible_travel_kmh', 0.0):,.0f} km/h (>800 km/h)"),
    ("R03_ROOTED_EMULATOR", lambda f, _c: f.get("rooted_or_emulator_flag", 0.0) >= 1.0, lambda _f: "Rooted device, emulator, or RAT overlay fingerprint detected"),
    ("R04_NEW_BEN_RAPID_DRAIN", lambda f, _c: f.get("mins_since_new_beneficiary", 9999.0) <= 15.0 and f.get("outflow_1h", 0.0) >= 25000.0, lambda f: f"New beneficiary {f.get('mins_since_new_beneficiary', 9999.0):.1f}m ago with INR {f.get('outflow_1h', 0.0):,.0f} outflow/1h"),
    ("R05_DORMANT_PASS_THROUGH", lambda f, _c: f.get("dormancy_break_flag", 0.0) >= 1.0 or (f.get("pass_through_ratio_1h", 0.0) >= 0.85 and f.get("inflow_1h", 0.0) >= 40000.0), lambda f: f"Dormancy break={int(f.get('dormancy_break_flag', 0))}, pass_through_1h={f.get('pass_through_ratio_1h', 0.0):.2f}"),
    ("R06_STRUCTURING_NEAR_50K", lambda f, _c: f.get("near_threshold_50k_count_24h", 0.0) >= 2.0, lambda f: f"{int(f.get('near_threshold_50k_count_24h', 0.0))} transfers in INR 45k-49.8k band (24h)"),
    ("R07_HIGH_FAN_IN_24H", lambda f, _c: f.get("fan_in_24h", 0.0) >= 3.0, lambda f: f"{int(f.get('fan_in_24h', 0.0))} unique senders in 24h"),
    ("R08_VPN_OR_TOR_ACTIVE", lambda f, _c: f.get("vpn_tor_active_30m", 0.0) >= 1.0, lambda _f: "VPN/Tor login detected within past 30 minutes"),
    ("R09_SHARED_DEVICE_FARM", lambda f, _c: f.get("accounts_sharing_device", 1.0) >= 3.0, lambda f: f"{int(f.get('accounts_sharing_device', 1.0))} accounts share device fingerprint"),
    ("R10_SHARED_PROXY_IP", lambda f, _c: f.get("accounts_sharing_ip_24h", 1.0) >= 3.0, lambda f: f"{int(f.get('accounts_sharing_ip_24h', 1.0))} accounts logged in from same IP (24h)"),
    ("R11_SUSPECT_REGISTRY_HIT", lambda f, _c: f.get("suspect_registry_hit_flag", 0.0) >= 1.0, lambda _f: "Matched I4C, bank consortium, or internal fraud registry"),
    ("R12_INCOME_SPIKE_RATIO", lambda f, _c: f.get("amount_to_income_ratio", 0.0) >= 2.5, lambda f: f"Transaction amount is {f.get('amount_to_income_ratio', 0.0):.2f}x declared monthly income"),
    ("R13_CIRCULAR_LAYERING", lambda f, c: c or f.get("cycle_participation_flag", 0.0) >= 1.0, lambda _f: "Account participates in a rapid 3-to-6-hop circular transfer loop"),
)


def evaluate_rules(
    features: Dict[str, float],
    in_cycle: bool = False,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Evaluate all 13 deterministic rules and return (capped_score_0_100, triggered_rules)."""
    hits = [_hit(rid, ev_fn(features)) for rid, pred, ev_fn in _RULE_CHECKS if pred(features, in_cycle)]
    score = min(100.0, sum(h["weight"] for h in hits))
    return round(float(score), 2), hits
