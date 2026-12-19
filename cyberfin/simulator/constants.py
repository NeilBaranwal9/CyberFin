"""Geography, persona, and utility constants for the adversarial simulator."""
from __future__ import annotations

import math
from typing import Dict, List, Tuple

# (city, country, lat, lon, pin_codes)
INDIA_CITIES: List[Tuple[str, str, float, float, List[str]]] = [
    ("Mumbai", "India", 19.0760, 72.8777, ["400001", "400050", "400053"]),
    ("Delhi", "India", 28.6139, 77.2090, ["110001", "110059", "110085"]),
    ("Bengaluru", "India", 12.9716, 77.5946, ["560001", "560034", "560100"]),
    ("Hyderabad", "India", 17.3850, 78.4867, ["500001", "500032", "500081"]),
    ("Chennai", "India", 13.0827, 80.2707, ["600001", "600028", "600042"]),
    ("Kolkata", "India", 22.5726, 88.3639, ["700001", "700091", "700064"]),
    ("Pune", "India", 18.5204, 73.8567, ["411001", "411014", "411057"]),
    ("Jaipur", "India", 26.9124, 75.7873, ["302001", "302017", "302020"]),
    ("Ahmedabad", "India", 23.0225, 72.5714, ["380001", "380015", "380054"]),
    ("Lucknow", "India", 26.8467, 80.9462, ["226001", "226010", "226020"]),
]

INTL_HUBS: List[Tuple[str, str, float, float]] = [
    ("Dubai", "UAE", 25.2048, 55.2708),
    ("Singapore", "Singapore", 1.3521, 103.8198),
    ("London", "UK", 51.5074, -0.1278),
    ("Frankfurt", "Germany", 50.1109, 8.6821),
    ("Bucharest", "Romania", 44.4268, 26.1025),
    ("Lagos", "Nigeria", 6.5244, 3.3792),
]

CITY_COORDS: Dict[str, Tuple[str, float, float]] = {
    **{c[0]: (c[1], c[2], c[3]) for c in INDIA_CITIES},
    **{h[0]: (h[1], h[2], h[3]) for h in INTL_HUBS},
}

HOTSPOT_PINS: List[Tuple[str, str]] = [
    ("110059", "Delhi"),
    ("700091", "Kolkata"),
    ("302020", "Jaipur"),
]

FIRST_NAMES: List[str] = [
    "Aarav", "Vivaan", "Aditya", "Rohan", "Karthik", "Vikram", "Siddharth", "Arjun",
    "Priya", "Ananya", "Sneha", "Neha", "Kavya", "Divya", "Meera", "Pooja",
    "Rahul", "Amit", "Suresh", "Deepak", "Manish", "Nikhil", "Rakesh", "Sunita",
    "Geeta", "Ramesh", "Farhan", "Imran", "Gurpreet", "Harpreet", "Shruti", "Ishita",
]

LAST_NAMES: List[str] = [
    "Sharma", "Verma", "Patel", "Nair", "Iyer", "Reddy", "Gupta", "Mehta",
    "Kumar", "Singh", "Joshi", "Rao", "Das", "Bose", "Kapoor", "Malhotra",
    "Khan", "Ansari", "Kulkarni", "Desai", "Chopra", "Bhat", "Menon", "Pillai",
]

CLEAN_OS_OPTIONS: List[str] = ["Android 14", "Android 15", "iOS 18", "iOS 17", "Windows 11", "macOS 15"]
SUSPECT_OS_OPTIONS: List[str] = ["Android 11 (Emulator)", "Android 12 (Rooted)", "Android 13 (Modified)"]

LEGACY_EVENT_MAP: Dict[str, str] = {
    "LOGIN_SUCCESS": "login_success",
    "LOGIN_FAILED": "login_fail",
    "PASSWORD_RESET": "password_reset",
    "NEW_BENEFICIARY": "new_device",
    "SIM_SWAP": "foreign_ip",
    "VPN_TOR_LOGIN": "foreign_ip",
    "RAT_SESSION_ACTIVE": "malware_signal",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    radius = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(a)))
