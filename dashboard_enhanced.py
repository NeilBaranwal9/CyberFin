import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import networkx as nx
import math
import html
import base64
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
import logging
import zlib
import os
import httpx

# Securely load environment variables
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from detection_engine_neo4j import CyberFinDetectorNeo4j
from gemini_explainer import GeminiExplainer
from repositories import AccountRepository

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    REPORTLAB_AVAILABLE = True
except Exception:
    REPORTLAB_AVAILABLE = False

# ==========================================
# PAGE CONFIGURATION
# ==========================================
st.set_page_config(page_title="CyberFin Fusion", layout="wide", page_icon="🛡️")

# ==========================================
# REFERENCE-STYLE LIGHT DASHBOARD CSS
# ==========================================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    :root {
        --bg: #F5F7FB;
        --card: #FFFFFF;
        --primary: #5B6CFF;
        --primary-dark: #3F4BD9;
        --text: #0F172A;
        --text-secondary: #64748B;
        --text-muted: #94A3B8;
        --border: #E6EAF2;
        --shadow: 0 10px 30px rgba(15,23,42,0.08);
    }
    .stApp {
        background: var(--bg);
        color: var(--text);
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }
    ::selection {
        background: #cfe1ff;
        color: #0F172A;
    }
    ::-moz-selection {
        background: #cfe1ff;
        color: #0F172A;
    }
    header[data-testid="stHeader"] {
        background: transparent;
        height: 0;
    }
    #MainMenu, footer { visibility: hidden; }
    .main .block-container {
        max-width: 1300px;
        padding-top: 24px;
        padding-bottom: 24px;
    }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f9fbff 0%, #f2f5fb 100%);
        border-right: 1px solid var(--border);
    }
    [data-testid="stSidebar"] * { color: var(--text) !important; }
    [data-testid="stMetric"] {
        background: linear-gradient(180deg, #ffffff 0%, #fbfcff 100%);
        border: 1px solid var(--border);
        padding: 18px;
        border-radius: 16px;
        box-shadow: var(--shadow);
    }
    [data-testid="stMetricLabel"] {
        color: var(--text-secondary) !important;
        font-weight: 600;
        letter-spacing: -0.01em;
    }
    [data-testid="stMetricValue"] { color: var(--text) !important; font-weight: 700; }
    h1, h2, h3, h4 { color: var(--text) !important; font-weight: 600 !important; letter-spacing: -0.02em; }
    .stButton > button, .stDownloadButton > button {
        border-radius: 10px;
        border: 1px solid var(--border);
        background: #f7f9ff;
        color: var(--text);
        font-weight: 600;
        padding: 8px 14px;
    }
    .stButton > button[kind="primary"] {
        background: linear-gradient(90deg, var(--primary) 0%, var(--primary-dark) 100%);
        border: none;
        color: #ffffff;
    }
    .stButton > button:disabled,
    .stDownloadButton > button:disabled {
        background: #EEF2F7 !important;
        border: 1px solid #D5DCE8 !important;
        color: #64748B !important;
        -webkit-text-fill-color: #64748B !important;
        opacity: 1 !important;
        cursor: not-allowed !important;
    }
    .stButton > button:disabled *,
    .stDownloadButton > button:disabled * {
        color: #64748B !important;
        -webkit-text-fill-color: #64748B !important;
        opacity: 1 !important;
    }
    [data-testid="stSidebar"] .stButton > button {
        background: #1F2937 !important;
        border: 1px solid #374151 !important;
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] .stButton > button * {
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
    }
    [data-testid="stSidebar"] .stButton > button:hover {
        background: #111827 !important;
        border-color: #4B5563 !important;
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] .stButton > button:hover * {
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
    }
    [data-baseweb="input"] > div, [data-baseweb="select"] > div, .stTextInput > div > div {
        border-radius: 12px !important;
        border-color: var(--border) !important;
        background: #ffffff !important;
    }
    [data-testid="stWidgetLabel"] p,
    [data-testid="stWidgetLabel"] label {
        color: #0F172A !important;
        -webkit-text-fill-color: #0F172A !important;
        font-weight: 600 !important;
    }
    [data-baseweb="select"] *,
    [data-baseweb="select"] span,
    [data-baseweb="select"] div {
        color: #0F172A !important;
        -webkit-text-fill-color: #0F172A !important;
    }
    [data-baseweb="input"] input,
    .stTextInput input,
    .stTextArea textarea,
    [data-baseweb="select"] input {
        color: #0F172A !important;
        -webkit-text-fill-color: #0F172A !important;
        caret-color: #0F172A !important;
    }
    [data-baseweb="input"] input::placeholder,
    .stTextInput input::placeholder,
    .stTextArea textarea::placeholder,
    [data-baseweb="select"] input::placeholder {
        color: #64748B !important;
        -webkit-text-fill-color: #64748B !important;
        opacity: 1 !important;
    }
    [data-testid="stDataFrame"] {
        border: 1px solid var(--border);
        border-radius: 16px;
        overflow: hidden;
        background: var(--card);
        box-shadow: var(--shadow);
    }
    .js-plotly-plot .plotly .xtick text,
    .js-plotly-plot .plotly .ytick text,
    .js-plotly-plot .plotly .legend text,
    .js-plotly-plot .plotly .gtitle,
    .js-plotly-plot .plotly .infolayer text,
    .js-plotly-plot .plotly .hovertext text {
        fill: #0F172A !important;
        color: #0F172A !important;
    }
    .js-plotly-plot .plotly .hovertext text {
        fill: #FFFFFF !important;
        color: #FFFFFF !important;
    }
    .st-key-landing_home,
    .st-key-landing_contact,
    .st-key-landing_help,
    .st-key-landing_about {
        position: fixed;
        top: auto;
        bottom: 26px;
        z-index: 40;
        pointer-events: auto;
    }
    .st-key-landing_home { left: calc(50% - 250px); width: 96px; }
    .st-key-landing_contact { left: calc(50% - 140px); width: 108px; }
    .st-key-landing_help { left: calc(50% - 18px); width: 74px; }
    .st-key-landing_about { left: calc(50% + 68px); width: 102px; }
    .st-key-landing_home button,
    .st-key-landing_contact button,
    .st-key-landing_help button,
    .st-key-landing_about button {
        border-radius: 999px !important;
        border: 1px solid rgba(255,255,255,0.16) !important;
        background: rgba(255,255,255,0.06) !important;
        color: #ffffff !important;
        font-size: 13px !important;
        font-weight: 600 !important;
        min-height: 34px !important;
        padding: 6px 14px !important;
        backdrop-filter: blur(6px);
    }
    .st-key-landing_home button[kind="primary"],
    .st-key-landing_contact button[kind="primary"],
    .st-key-landing_help button[kind="primary"],
    .st-key-landing_about button[kind="primary"] {
        background: rgba(255,255,255,0.18) !important;
        border-color: rgba(255,255,255,0.35) !important;
    }
    .st-key-landing_get_started,
    .st-key-landing_login {
        position: fixed;
        top: auto;
        bottom: 26px;
        z-index: 40;
        pointer-events: auto;
    }
    .st-key-landing_get_started { right: 136px; width: 112px; }
    .st-key-landing_login { right: 28px; width: 90px; }
    .st-key-landing_get_started button {
        border-radius: 999px !important;
        min-height: 36px !important;
        padding: 8px 14px !important;
        background: #7C3AED !important;
        color: #ffffff !important;
        border: none !important;
        font-weight: 700 !important;
    }
    .st-key-landing_login button {
        border-radius: 999px !important;
        min-height: 36px !important;
        padding: 8px 14px !important;
        background: transparent !important;
        color: #ffffff !important;
        border: 1px solid rgba(255,255,255,0.35) !important;
        font-weight: 700 !important;
    }
    .landing-wrap {
        min-height: 100vh;
        width: 100vw;
        background: radial-gradient(1200px 500px at 50% 20%, rgba(46,242,255,0.16), transparent 58%), linear-gradient(180deg, #05060A 0%, #0B0F17 55%, #0D121D 100%);
        border: none;
        border-radius: 0;
        position: fixed;
        inset: 0;
        z-index: 10;
        overflow: hidden;
        padding: 24px 28px 90px 28px;
        margin: 0;
        pointer-events: none;
    }
    .landing-cutout {
        position: absolute;
        pointer-events: none;
        z-index: 11;
        opacity: 0.32;
        mix-blend-mode: screen;
        filter: saturate(1.12) contrast(1.04);
        background-repeat: no-repeat;
        background-position: center;
        background-size: cover;
    }
    .landing-cutout.one {
        left: -2vw;
        top: 13vh;
        width: 40vw;
        height: 64vh;
        mask-image: radial-gradient(circle at 62% 48%, rgba(0,0,0,1) 0%, rgba(0,0,0,0.78) 42%, rgba(0,0,0,0.15) 72%, rgba(0,0,0,0) 100%);
        -webkit-mask-image: radial-gradient(circle at 62% 48%, rgba(0,0,0,1) 0%, rgba(0,0,0,0.78) 42%, rgba(0,0,0,0.15) 72%, rgba(0,0,0,0) 100%);
    }
    .landing-cutout.two {
        right: -3vw;
        bottom: 8vh;
        width: 35vw;
        height: 60vh;
        opacity: 0.26;
        mask-image: radial-gradient(circle at 38% 52%, rgba(0,0,0,1) 0%, rgba(0,0,0,0.8) 44%, rgba(0,0,0,0.18) 74%, rgba(0,0,0,0) 100%);
        -webkit-mask-image: radial-gradient(circle at 38% 52%, rgba(0,0,0,1) 0%, rgba(0,0,0,0.8) 44%, rgba(0,0,0,0.18) 74%, rgba(0,0,0,0) 100%);
    }
    .landing-nav-anchor { height: 62px; }
    .landing-panel {
        position: absolute;
        left: 50%;
        top: 68%;
        transform: translate(-50%, -50%);
        width: min(760px, 88vw);
        z-index: 24;
        pointer-events: none;
        border-radius: 14px;
        border: 1px solid rgba(255,255,255,0.18);
        background: rgba(11,15,23,0.52);
        backdrop-filter: blur(6px);
        padding: 18px 20px;
        text-align: center;
    }
    .landing-panel h3 {
        color: #ffffff !important;
        margin: 0 0 8px 0;
        font-size: 22px;
        font-weight: 700 !important;
    }
    .landing-panel p {
        color: #cbd5e1 !important;
        margin: 0;
        font-size: 14px;
        line-height: 1.5;
    }
    .landing-card {
        width: 360px;
        height: 210px;
        margin: 36px auto 24px auto;
        background: radial-gradient(circle at 20% 0%, rgba(34,211,238,0.22), transparent 55%), #0E111A;
        border: 1px solid #1F2433;
        border-radius: 18px;
        box-shadow: 0 26px 60px rgba(10,15,30,0.7), 0 0 24px rgba(46,242,255,0.2);
        transform: perspective(820px) rotateX(18deg) rotateY(-20deg) rotateZ(-6deg);
        position: relative;
        animation: floatCard 4s ease-in-out infinite;
        overflow: hidden;
    }
    .landing-card::before {
        content: "";
        position: absolute;
        inset: 0;
        background-image: radial-gradient(rgba(255,255,255,0.08) 0.9px, transparent 0.9px);
        background-size: 6px 6px;
        opacity: 0.5;
    }
    .landing-card .row {
        position: relative;
        z-index: 2;
        color: #FFF;
        font-size: 36px;
        font-weight: 700;
        padding: 24px 26px 0 26px;
        line-height: 1.2;
    }
    .landing-card .row.small {
        font-size: 42px;
        padding-top: 14px;
    }
    .landing-headline {
        text-align: center;
        color: #FFFFFF;
        font-size: 68px;
        line-height: 1.05;
        letter-spacing: -0.02em;
        font-weight: 700;
        margin-top: 18px;
    }
    .landing-grad {
        background: linear-gradient(90deg, #22D3EE 0%, #60A5FA 45%, #8B5CF6 100%);
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
    }
    .landing-sub {
        text-align: center;
        color: #9CA3AF;
        font-size: 17px;
        max-width: 760px;
        margin: 12px auto 0 auto;
        font-weight: 600;
    }
    .landing-desc {
        text-align: center;
        color: #cbd5e1;
        font-size: 15px;
        max-width: 860px;
        margin: 10px auto 0 auto;
        line-height: 1.45;
    }
    .landing-features {
        text-align: center;
        color: #b8c5da;
        font-size: 14px;
        margin-top: 12px;
        letter-spacing: 0.01em;
    }
    .landing-note {
        text-align: center;
        color: #cbd5e1;
        margin-top: 14px;
        font-size: 15px;
        letter-spacing: 0.01em;
    }
    @keyframes floatCard {
        0%, 100% { transform: perspective(820px) rotateX(18deg) rotateY(-20deg) rotateZ(-6deg) translateY(0px); }
        50% { transform: perspective(820px) rotateX(18deg) rotateY(-20deg) rotateZ(-6deg) translateY(-12px); }
    }
    .victim-popup {
        background-color: #fff8dc;
        border-left: 5px solid #f59e0b;
        padding: 15px;
        margin: 10px 0;
        border-radius: 12px;
        color: #7c5a12 !important;
        border: 1px solid #f9ddb1;
    }
    .victim-popup h4, .victim-popup p, .victim-popup ul, .victim-popup li, .victim-popup strong {
        color: #7c5a12 !important; 
    }
    .alert-critical {
        background-color: #fee2e2;
        border-left: 5px solid #ef4444;
        padding: 15px;
        margin: 10px 0;
        border-radius: 12px;
        color: #991b1b;
        font-weight: bold;
        border: 1px solid #fecaca;
    }
    blockquote {
        background-color: #eef2ff;
        border-left: 4px solid #5B6CFF;
        padding: 15px;
        border-radius: 8px;
        color: #1e3a8a;
        font-size: 0.95rem;
    }
    [data-testid="stAlert"] {
        color: #111827 !important;
    }
    [data-testid="stAlert"] * {
        color: #111827 !important;
        -webkit-text-fill-color: #111827 !important;
    }
    .status-badge {
        display: inline-block;
        padding: 6px 12px;
        border-radius: 999px;
        font-weight: 700;
        font-size: 12px;
        letter-spacing: 0.01em;
        margin-left: 8px;
    }
    .status-active {
        background: #DCFCE7;
        color: #166534;
        border: 1px solid #86EFAC;
    }
    .status-frozen {
        background: #FEE2E2;
        color: #991B1B;
        border: 1px solid #FCA5A5;
    }
    .status-review {
        background: #FFEDD5;
        color: #9A3412;
        border: 1px solid #FDBA74;
    }
</style>
""", unsafe_allow_html=True)

# ==========================================
# SESSION STATE INITIALIZATION
# ==========================================
if "ai_outputs" not in st.session_state:
    st.session_state.ai_outputs = {}

if "current_viewed_account" not in st.session_state:
    st.session_state.current_viewed_account = None

if "last_tx_receipt" not in st.session_state:
    st.session_state.last_tx_receipt = None

# ==========================================
# DATA LOADING
# ==========================================
@st.cache_data
def load_data():
    cyber_path = BASE_DIR / "cyber_events.csv"
    txn_path = BASE_DIR / "transactions.csv"
    if not cyber_path.exists() or not txn_path.exists():
        empty_cyber = pd.DataFrame(columns=["timestamp", "account_id", "event_type", "ip", "device", "location"])
        empty_txn = pd.DataFrame(columns=["timestamp", "account_id", "amount", "beneficiary", "type"])
        return empty_cyber, empty_txn
    cyber = pd.read_csv(cyber_path, encoding="utf-8")
    txns = pd.read_csv(txn_path, encoding="utf-8")
    cyber["timestamp"] = pd.to_datetime(cyber["timestamp"], errors="coerce")
    txns["timestamp"] = pd.to_datetime(txns["timestamp"], errors="coerce")
    return cyber, txns

@st.cache_resource
def initialize_detector(cyber, txns):
    use_neo4j = os.getenv("USE_NEO4J", "false").lower() == "true"
    detector = CyberFinDetectorNeo4j(cyber, txns, use_neo4j=use_neo4j)
    stats = detector.build_graph()
    detector.db_stats = stats
    return detector

@st.cache_resource
def initialize_explainer():
    return GeminiExplainer()

@st.cache_resource
def initialize_repo():
    return AccountRepository()

# ==========================================
# HELPER FUNCTIONS
# ==========================================
FAKE_JOB_ADS = [
    "💰 Earn ₹15,000/week from home! No experience needed. Just receive & transfer payments.",
    "🏠 Work From Home - Payment Processing Agent. ₹20k/month guaranteed. Easy work, flexible hours!",
    "💼 Urgent Hiring: Financial Assistant. Handle transactions from home. ₹18k/week + bonus!",
    "📱 Instagram Opportunity: Be a payment coordinator. ₹25k/month. DM for details!",
    "🎯 Student-Friendly Job: Process payments part-time. ₹12k/week. No investment required!"
]

def show_victim_popup(account_id):
    safe_account = html.escape(str(account_id))
    idx = zlib.crc32(str(account_id).encode("utf-8")) % len(FAKE_JOB_ADS)
    fake_ad = html.escape(FAKE_JOB_ADS[idx])
    st.markdown(f"""
    <div class="victim-popup">
        <h4>Likely Recruitment Scenario</h4>
        <p><strong>Account:</strong> {safe_account}</p>
        <p><strong>Illustrative lure pattern:</strong></p>
        <p style="font-style: italic; padding: 10px; background: rgba(255,255,255,0.5); border-radius: 5px; border: 1px solid #d39e00;">
            "{fake_ad}"
        </p>
        <p><strong>Typical progression:</strong></p>
        <ul>
            <li>Target responded thinking it was a legitimate payment-agent job</li>
            <li>Recruiter requested bank details for incoming funds</li>
            <li>Account used to receive and forward illicit proceeds</li>
            <li>Account holder may remain unaware of laundering exposure</li>
        </ul>
    </div>
    """, unsafe_allow_html=True)

def export_sar_report(flagged_accounts, rings):
    report_data = []
    for acc in flagged_accounts[:50]: 
        report_data.append({
            'Report_Date': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'Account_ID': acc['account_id'],
            'Risk_Score': acc['risk_score'],
            'Status': 'CRITICAL' if acc['risk_score'] >= 70 else 'HIGH',
            'Cyber_Flags': ', '.join(acc['cyber_flags']) if acc['cyber_flags'] else 'None',
            'Financial_Flags': ', '.join(acc['financial_flags']) if acc['financial_flags'] else 'None',
            'Recommended_Action': 'FREEZE_IMMEDIATELY' if acc['risk_score'] >= 80 else 'MANUAL_REVIEW',
            'Ring_Membership': 'Under Investigation'
        })
    return pd.DataFrame(report_data)

def _read_markdown_file(filename):
    file_path = BASE_DIR / filename
    try:
        return file_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("Failed reading %s: %s", file_path, exc)
        return f"{filename} not found."

def load_contact_us_content():
    return _read_markdown_file("contact_us.md")

def load_about_us_content():
    return _read_markdown_file("about_us.md")

def load_help_content():
    return _read_markdown_file("help.md")

def image_to_data_uri(file_path):
    path = BASE_DIR / file_path
    try:
        ext = path.suffix.lower()
        mime = "image/jpeg" if ext in [".jpg", ".jpeg"] else "image/webp" if ext == ".webp" else "application/octet-stream"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    except OSError as exc:
        logger.debug("Optional asset %s unavailable: %s", path, exc)
        return ""

def status_badge(status):
    if status == "FROZEN":
        return '<span class="status-badge status-frozen">FROZEN</span>'
    if status == "UNDER_REVIEW":
        return '<span class="status-badge status-review">UNDER REVIEW</span>'
    return '<span class="status-badge status-active">ACTIVE</span>'

def safe_post_json(url, payload=None, timeout=4.0):
    try:
        with httpx.Client(timeout=timeout) as client:
            res = client.post(url, json=payload or {})
        return res
    except Exception:
        return None

def safe_get_json(url, timeout=4.0):
    try:
        with httpx.Client(timeout=timeout) as client:
            res = client.get(url)
        return res
    except Exception:
        return None


def fetch_backend_graph():
    response = safe_get_json(f"{backend_base_url}/graph")
    if response is None:
        return None, "Backend unreachable. Start FastAPI backend."
    if response.status_code >= 300:
        try:
            detail = response.json().get("detail", response.text)
        except Exception:
            detail = response.text
        return None, f"Graph unavailable: {detail}"
    return response.json(), None


def render_transaction_graph(graph_payload, plot_key):
    nodes = graph_payload.get("nodes", [])
    edges = graph_payload.get("edges", [])

    if not nodes:
        st.info("No accounts in Neo4j yet. Create a transaction to seed the graph.")
        return

    graph = nx.DiGraph()
    for node in nodes:
        node_id = str(node.get("id"))
        graph.add_node(
            node_id,
            status=(node.get("status") or "ACTIVE"),
            risk_score=int(node.get("risk_score") or 0),
        )
    for edge in edges:
        source = str(edge.get("source"))
        target = str(edge.get("target"))
        if source and target:
            graph.add_edge(
                source,
                target,
                status=(edge.get("status") or "APPROVED"),
                amount=float(edge.get("amount") or 0.0),
                txn_id=str(edge.get("txn_id") or ""),
            )

    if graph.number_of_nodes() == 1:
        only_node = next(iter(graph.nodes()))
        pos = {only_node: (0.0, 0.0)}
    else:
        k = max(0.35, 1.0 / math.sqrt(max(graph.number_of_nodes(), 2)))
        pos = nx.spring_layout(graph.to_undirected(), seed=42, k=k, iterations=60)

    approved_edge_trace = go.Scatter(
        x=[],
        y=[],
        line=dict(width=1.4, color="#2563EB"),
        hoverinfo="none",
        mode="lines",
        name="APPROVED",
    )
    blocked_edge_trace = go.Scatter(
        x=[],
        y=[],
        line=dict(width=1.6, color="#6B7280"),
        hoverinfo="none",
        mode="lines",
        name="BLOCKED",
    )

    for source, target, attrs in graph.edges(data=True):
        x0, y0 = pos[source]
        x1, y1 = pos[target]
        target_trace = blocked_edge_trace if attrs.get("status") == "BLOCKED" else approved_edge_trace
        target_trace["x"] += tuple([x0, x1, None])
        target_trace["y"] += tuple([y0, y1, None])

    node_x = []
    node_y = []
    node_text = []
    node_color = []
    for node_id, attrs in graph.nodes(data=True):
        x, y = pos[node_id]
        node_x.append(x)
        node_y.append(y)
        status = attrs.get("status", "ACTIVE")
        risk = int(attrs.get("risk_score") or 0)
        node_text.append(f"{node_id}<br>Status: {status}<br>Risk: {risk}")
        if status == "FROZEN":
            node_color.append("#DC2626")
        elif status == "UNDER_REVIEW":
            node_color.append("#EA580C")
        else:
            node_color.append("#16A34A")

    node_trace = go.Scatter(
        x=node_x,
        y=node_y,
        hovertext=node_text,
        mode="markers+text",
        hoverinfo="text",
        textposition="top center",
        text=[str(node) for node in graph.nodes()],
        marker=dict(showscale=False, size=14, line_width=1.5, color=node_color, line=dict(color="#E2E8F0")),
        textfont=dict(color="#1F2937", size=11),
        name="Accounts",
    )

    fig = go.Figure(
        data=[approved_edge_trace, blocked_edge_trace, node_trace],
        layout=go.Layout(
            title=dict(text="Neo4j Transaction Graph", font=dict(color="#0F172A")),
            showlegend=True,
            hovermode="closest",
            margin=dict(b=0, l=0, r=0, t=42),
            plot_bgcolor="rgba(255,255,255,0)",
            paper_bgcolor="rgba(255,255,255,0)",
            xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
            yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        ),
    )
    st.plotly_chart(fig, use_container_width=True, key=plot_key)
    st.caption(f"Accounts: {len(nodes)} | Transfers: {len(edges)}")

def build_receipt_pdf(txn, verdict):
    """Generate a clean transaction receipt PDF."""
    if not REPORTLAB_AVAILABLE:
        return None

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    y = height - 60
    c.setFont("Helvetica-Bold", 28)
    c.drawString(72, y, "Transaction Receipt")

    c.setFont("Helvetica", 12)
    c.drawRightString(width - 72, y, f"Receipt #{txn.get('txn_id', 'N/A')}")
    y -= 28
    c.drawRightString(width - 72, y, datetime.now().strftime("%B %d, %Y %H:%M:%S"))

    y -= 50
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, y, "Details")

    y -= 24
    c.setFont("Helvetica", 13)
    rows = [
        ("From Account", str(txn.get("from_account", "N/A"))),
        ("To Account", str(txn.get("to_account", "N/A"))),
        ("Transaction ID", str(txn.get("txn_id", "N/A"))),
        ("Amount", f"{float(txn.get('amount', 0.0)):.2f}"),
        ("Timestamp", str(txn.get("timestamp", "N/A"))),
        ("Result", verdict),
        ("Txn Status", str(txn.get("status", "N/A"))),
    ]

    for key, value in rows:
        c.setFont("Helvetica-Bold", 12)
        c.drawString(72, y, f"{key}:")
        c.setFont("Helvetica", 12)
        c.drawString(210, y, value)
        y -= 22

    y -= 8
    c.setLineWidth(0.8)
    c.line(72, y, width - 72, y)
    y -= 28
    c.setFont("Helvetica", 12)
    c.drawString(72, y, "Generated by CyberFin Fusion")

    c.save()
    buffer.seek(0)
    return buffer.getvalue()

# ==========================================
# MAIN APP EXECUTION
# ==========================================
# Landing gate state
if "dashboard_landing_done" not in st.session_state:
    st.session_state.dashboard_landing_done = False
if "landing_nav_tab" not in st.session_state:
    st.session_state.landing_nav_tab = "Home"

# Cover landing page shown first
if not st.session_state.dashboard_landing_done:
    panel_copy = {
        "Home": ("Home", "Welcome to CyberFin Fusion. This landing page is now interactive and routes to your core dashboard."),
        "Contact Us": ("Contact Us", load_contact_us_content()),
        "Help": ("Help", load_help_content()),
        "About Us": ("About Us", load_about_us_content()),
        "Login": ("Access", "Click 'Get started' to enter the local investigation console.")
    }

    cutout_1 = image_to_data_uri("1.jpg")
    cutout_2 = image_to_data_uri("2.webp")
    cutout_html = ""
    if cutout_1:
        cutout_html += f'<div class="landing-cutout one" style="background-image:url(\'{cutout_1}\');"></div>'
    if cutout_2:
        cutout_html += f'<div class="landing-cutout two" style="background-image:url(\'{cutout_2}\');"></div>'

    home_html = f"""
    <div class="landing-wrap">
        {cutout_html}
        <div class="landing-nav-anchor"></div>
        <div class="landing-card">
            <div class="row">CYBER</div>
            <div class="row small">FUSION</div>
        </div>
        <div class="landing-headline">
            <span class="landing-grad">CyberFin</span>
        </div>
        <div class="landing-sub">Unified Cyber-Financial Intelligence</div>
        <div class="landing-desc">Detect and stop money mule networks by linking cyber threats with financial transactions in real time.</div>
        <div class="landing-features">Graph Detection • Real-Time Risk • AI Explanations • AML + Cyber Fusion</div>
        <div class="landing-note"><strong>CyberFin Fusion</strong></div>
    </div>
    """

    if st.session_state.landing_nav_tab == "Home":
        landing_html = home_html
    else:
        page_title, page_body = panel_copy.get(st.session_state.landing_nav_tab, panel_copy["Home"])
        page_body_html = html.escape(page_body).replace("\n", "<br>")
        landing_html = f"""
        <div class="landing-wrap">
            {cutout_html}
            <div class="landing-nav-anchor"></div>
            <div class="landing-panel" style="top: 46%; width:min(980px,92vw); pointer-events:auto;">
                <h3>{html.escape(page_title)}</h3>
                <p style="text-align:left; white-space:normal;">{page_body_html}</p>
            </div>
        </div>
        """

    st.markdown(
        f"""
        <style>
            [data-testid="stSidebar"] {{ display: none !important; }}
            .stApp {{ background: #05060A !important; }}
            [data-testid="stAppViewContainer"] {{ background: #05060A !important; }}
            .main .block-container {{ max-width: 100% !important; padding: 0 !important; margin: 0 !important; }}
        </style>
        {landing_html}
        """,
        unsafe_allow_html=True
    )
    l_sp_l, l_nav1, l_nav2, l_nav3, l_nav4, l_sp_r, l_act1, l_act2 = st.columns([1.3, 0.9, 1.05, 0.7, 0.9, 2.8, 1.0, 0.8])
    with l_nav1:
        if st.button("Home", key="landing_home", type="primary" if st.session_state.landing_nav_tab == "Home" else "secondary", use_container_width=True):
            st.session_state.landing_nav_tab = "Home"
            st.rerun()
    with l_nav2:
        if st.button("Contact Us", key="landing_contact", type="primary" if st.session_state.landing_nav_tab == "Contact Us" else "secondary", use_container_width=True):
            st.session_state.landing_nav_tab = "Contact Us"
            st.rerun()
    with l_nav3:
        if st.button("Help", key="landing_help", type="primary" if st.session_state.landing_nav_tab == "Help" else "secondary", use_container_width=True):
            st.session_state.landing_nav_tab = "Help"
            st.rerun()
    with l_nav4:
        if st.button("About Us", key="landing_about", type="primary" if st.session_state.landing_nav_tab == "About Us" else "secondary", use_container_width=True):
            st.session_state.landing_nav_tab = "About Us"
            st.rerun()
    with l_act1:
        if st.button("Get started", key="landing_get_started", use_container_width=True):
            st.session_state.dashboard_landing_done = True
            st.rerun()
    with l_act2:
        if st.button("Login", key="landing_login", use_container_width=True):
            st.session_state.landing_nav_tab = "Login"
            st.rerun()
    st.stop()

st.title("🏦 CyberFin Fusion - Enterprise Financial Intelligence")
st.markdown("<p style='color: #64748B; font-size: 1.05rem;'>Unified Anti-Money Laundering & Threat Detection Portal</p>", unsafe_allow_html=True)

cyber_df, txn_df = load_data()
if cyber_df.empty and txn_df.empty:
    st.error("Data files not found (`cyber_events.csv`, `transactions.csv`). Run `python data_generator.py` first.")
    st.stop()

detector = initialize_detector(cyber_df, txn_df)
explainer = initialize_explainer()
repo = initialize_repo()
backend_base_url = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
all_accounts_set = set(cyber_df["account_id"].astype(str).unique()) | set(txn_df["account_id"].astype(str).unique())

st.sidebar.header("⚙️ Controls")

# Gemini AI Status
if explainer.api_available:
    st.sidebar.success("✅ Gemini AI: Active (google-genai)", icon="🤖")
else:
    st.sidebar.warning("⚠️ Gemini AI: Offline Fallback", icon="⚠️")
    st.sidebar.info("Add GEMINI_API_KEY to your .env file to enable live AI generation.")

# Graph Database Status (truthful)
if hasattr(detector, "db_stats"):
    db_type = detector.db_stats.get("database", "Unknown")
    nodes = detector.db_stats.get("nodes", 0)
    edges = detector.db_stats.get("edges", 0)
    if "Neo4j" in db_type:
        st.sidebar.success("✅ Graph DB: Neo4j (Connected)", icon="🗄️")
    else:
        st.sidebar.info(f"ℹ️ Graph DB: {db_type}", icon="🗄️")
    st.sidebar.caption(f"📊 {nodes:,} nodes, {edges:,} edges")

if repo.client:
    st.sidebar.success("✅ Accounts DB: Supabase", icon="🧱")
else:
    st.sidebar.info("ℹ️ Accounts DB: Local SQLite (durable)", icon="💾")

risk_threshold = st.sidebar.slider("Risk Score Threshold", 0, 100, 50)

st.sidebar.subheader("📅 Timeline Filter")
min_time = cyber_df["timestamp"].min()
max_time = cyber_df["timestamp"].max()
total_hours = max(1, int(math.ceil((max_time - min_time).total_seconds() / 3600.0))) if pd.notna(min_time) and pd.notna(max_time) else 24
time_range = st.sidebar.slider("Select Time Range (hours before latest event)", min_value=0, max_value=total_hours, value=(0, total_hours))

time_start = max_time - timedelta(hours=time_range[1])
time_end = max_time - timedelta(hours=time_range[0])
filtered_cyber = cyber_df[(cyber_df["timestamp"] >= time_start) & (cyber_df["timestamp"] <= time_end)]
filtered_txns = txn_df[(txn_df["timestamp"] >= time_start) & (txn_df["timestamp"] <= time_end)]

if time_range == (0, total_hours):
    active_detector = detector
else:
    active_detector = CyberFinDetectorNeo4j(filtered_cyber, filtered_txns, use_neo4j=False, reference_time=time_end)
    active_detector.build_graph()

st.sidebar.info(f"📊 Showing {len(filtered_cyber):,} events and {len(filtered_txns):,} transactions")

VIEW_OPTIONS = ["Dashboard", "Live Graph", "Account Lookup", "Ring Analysis", "Initiate Transaction"]
if "view_mode" not in st.session_state or st.session_state.view_mode not in VIEW_OPTIONS:
    st.session_state.view_mode = VIEW_OPTIONS[0]

top_title, top_overview, top_graph, top_account, top_ring, top_txn, top_spacer = st.columns([2.1, 0.9, 1.1, 1.2, 1.1, 1.3, 1.9])
with top_title:
    st.markdown("**CyberFin Fusion Console**")
with top_overview:
    if st.button("Overview", key="e_top_overview", type="primary" if st.session_state.view_mode == "Dashboard" else "secondary", use_container_width=True):
        st.session_state.view_mode = "Dashboard"
        st.rerun()
with top_graph:
    if st.button("Live Graph", key="e_top_live_graph", type="primary" if st.session_state.view_mode == "Live Graph" else "secondary", use_container_width=True):
        st.session_state.view_mode = "Live Graph"
        st.rerun()
with top_account:
    if st.button("Account Lookup", key="e_top_account", type="primary" if st.session_state.view_mode == "Account Lookup" else "secondary", use_container_width=True):
        st.session_state.view_mode = "Account Lookup"
        st.rerun()
with top_ring:
    if st.button("Ring Analysis", key="e_top_ring", type="primary" if st.session_state.view_mode == "Ring Analysis" else "secondary", use_container_width=True):
        st.session_state.view_mode = "Ring Analysis"
        st.rerun()
with top_txn:
    if st.button("Initiate Transaction", key="e_top_txn", type="primary" if st.session_state.view_mode == "Initiate Transaction" else "secondary", use_container_width=True):
        st.session_state.view_mode = "Initiate Transaction"
        st.rerun()

view_mode = st.session_state.view_mode

# ------------------------------------------
# VIEW: DASHBOARD
# ------------------------------------------
if view_mode == "Dashboard":
    col1, col2, col3, col4, col5, col6 = st.columns(6)
    flagged_accounts = active_detector.get_flagged_accounts(threshold=risk_threshold)
    rings = active_detector.detect_mule_rings()
    
    with col1: st.metric("🚨 Flagged Accounts", len(flagged_accounts))
    with col2: st.metric("🔗 Mule Rings Detected", len(rings))
    with col3: st.metric("📊 Total Events", f"{len(filtered_cyber):,}")
    with col4: st.metric("💰 Total Transactions", f"{len(filtered_txns):,}")
    with col5: st.metric("🧊 Frozen Accounts", repo.frozen_accounts_count())
    with col6: st.metric("⛔ Blocked Txns", repo.blocked_transactions_count())

    st.subheader("⚠️ High-Risk Accounts")
    if flagged_accounts:
        risk_data = []
        for acc in flagged_accounts[:20]:
            rec = repo.get_account(acc["account_id"]) or repo.ensure_account(acc["account_id"])
            risk_data.append({
                'Account': acc['account_id'],
                'Risk Score': acc['risk_score'],
                'Status': rec.get("status", "ACTIVE"),
                'Cyber Flags': ', '.join(acc['cyber_flags']) if acc['cyber_flags'] else 'None',
                'Financial Flags': ', '.join(acc['financial_flags']) if acc['financial_flags'] else 'None'
            })
        df_risks = pd.DataFrame(risk_data)
        st.dataframe(df_risks, use_container_width=True)

        full_risk_df = pd.DataFrame({"Risk Score": [acc["risk_score"] for acc in flagged_accounts]})
        fig_risk = px.histogram(full_risk_df, x='Risk Score', nbins=20, title=f"Risk Score Distribution (n={len(flagged_accounts)})", color_discrete_sequence=['#5B6CFF'])
        fig_risk.update_layout(
            template="plotly_white",
            plot_bgcolor='rgba(255,255,255,0)',
            paper_bgcolor='rgba(255,255,255,0)',
            font=dict(color="#0F172A"),
            legend=dict(font=dict(color="#0F172A"))
        )
        st.plotly_chart(fig_risk, use_container_width=True)
    
    st.subheader("🔗 Detected Mule Rings")
    if rings:
        ring_data = [{'Ring ID': ring['ring_id'], 'Accounts': ring['size'], 'Shared Beneficiaries': ', '.join(ring['shared_beneficiaries'])} for ring in rings[:10]]
        df_rings = pd.DataFrame(ring_data)
        st.dataframe(df_rings, use_container_width=True)
    
    st.subheader("📈 Event Timeline")
    event_counts = filtered_cyber.groupby([pd.Grouper(key='timestamp', freq='1h'), 'event_type']).size().reset_index(name='count')
    fig_timeline = px.line(event_counts, x='timestamp', y='count', color='event_type', title="Cyber Events Over Time", color_discrete_sequence=px.colors.qualitative.Set2)
    fig_timeline.update_layout(
        template="plotly_white",
        plot_bgcolor='rgba(255,255,255,0)',
        paper_bgcolor='rgba(255,255,255,0)',
        font=dict(color="#0F172A"),
        legend=dict(
            font=dict(color="#0F172A", size=18),
            title=dict(font=dict(color="#0F172A", size=20))
        ),
        height=620,
        margin=dict(l=20, r=20, t=60, b=20)
    )
    st.plotly_chart(fig_timeline, use_container_width=True)

# ------------------------------------------
# VIEW: LIVE GRAPH
# ------------------------------------------
elif view_mode == "Live Graph":
    st.subheader("🕸️ Network Graph Visualization")
    st.caption("Displays live backend transaction graph (Neo4j or durable local SQLite store).")
    refresh_col, spacer_col = st.columns([1, 5])
    with refresh_col:
        refresh_clicked = st.button("Refresh Graph", key="refresh_graph_live")
    if refresh_clicked:
        st.rerun()

    graph_payload, graph_error = fetch_backend_graph()
    if graph_error:
        st.warning(graph_error)
    else:
        render_transaction_graph(graph_payload, "live_neo4j_graph")

    st.markdown("---")
    st.subheader("🔗 Mule Ring Network Graph")
    st.caption("Shows real observed transaction edges between ring accounts and shared beneficiaries.")

    rings = active_detector.detect_mule_rings()
    if not rings:
        st.info("No mule rings detected in current analysis dataset.")
    else:
        ring_choices = rings[:20]
        selected_ring_pos = st.selectbox(
            "Select Ring to Visualize",
            options=list(range(len(ring_choices))),
            format_func=lambda idx: f"Ring {ring_choices[idx]['ring_id']} ({ring_choices[idx]['size']} accounts, risk {ring_choices[idx].get('ring_risk_score', 0):.1f})",
            key="live_graph_ring_selector",
        )
        ring = ring_choices[selected_ring_pos]
        ring_idx = ring["ring_id"]
        ring_risk = float(ring.get("ring_risk_score", 0.0))

        st.info(
            f"Visualizing Ring {ring_idx}: {ring['size']} accounts, "
            f"{len(ring['shared_beneficiaries'])} shared beneficiaries, risk {ring_risk:.1f}/100"
        )

        subgraph = nx.Graph()
        max_nodes = 180
        allowed_bens = set(ring["shared_beneficiaries"])
        accounts_set = set(ring["accounts"][: max(1, max_nodes - min(8, len(allowed_bens)))])

        if len(ring["accounts"]) > len(accounts_set):
            st.warning(f"Graph limited to {max_nodes} nodes for performance. Showing {len(accounts_set)} accounts.")

        ring_txns = filtered_txns[
            filtered_txns["account_id"].astype(str).isin(accounts_set)
            & filtered_txns["beneficiary"].astype(str).isin(allowed_bens)
        ]
        for row in ring_txns.itertuples(index=False):
            subgraph.add_edge(str(row.account_id), str(row.beneficiary), amount=float(row.amount))

        if subgraph.number_of_nodes() == 0:
            st.info("No edges available for selected ring.")
        else:
            # Deterministic bipartite layout keeps rendering fast for large rings.
            pos = {}
            account_nodes = [n for n in subgraph.nodes() if str(n).startswith("ACC_")]
            beneficiary_nodes = [n for n in subgraph.nodes() if str(n).startswith("BEN_")]
            for idx, node in enumerate(account_nodes):
                y = 1 - (2 * idx / max(1, len(account_nodes) - 1)) if len(account_nodes) > 1 else 0
                pos[node] = (-1.0, y)
            for idx, node in enumerate(beneficiary_nodes):
                y = 1 - (2 * idx / max(1, len(beneficiary_nodes) - 1)) if len(beneficiary_nodes) > 1 else 0
                pos[node] = (1.0, y)
            for node in subgraph.nodes():
                if node not in pos:
                    pos[node] = (0.0, 0.0)
            edge_trace = go.Scatter(x=[], y=[], line=dict(width=0.8, color='#94A3B8'), hoverinfo='none', mode='lines')
            for edge in subgraph.edges():
                x0, y0 = pos[edge[0]]
                x1, y1 = pos[edge[1]]
                edge_trace['x'] += tuple([x0, x1, None])
                edge_trace['y'] += tuple([y0, y1, None])

            node_trace = go.Scatter(
                x=[], y=[], text=[], mode='markers+text', hoverinfo='text',
                marker=dict(showscale=False, size=10, line_width=2, color=[]),
                textfont=dict(color="#1F2937", size=13)
            )
            for node in subgraph.nodes():
                x, y = pos[node]
                node_trace['x'] += tuple([x])
                node_trace['y'] += tuple([y])
                node_trace['text'] += tuple([node[:15]])
                if node.startswith('ACC_'):
                    node_trace['marker']['color'] += tuple(['#EF4444'])
                elif node.startswith('BEN_'):
                    node_trace['marker']['color'] += tuple(['#F59E0B'])
                elif node.startswith('DEV_'):
                    node_trace['marker']['color'] += tuple(['#06B6D4'])
                elif node.startswith('IP_'):
                    node_trace['marker']['color'] += tuple(['#3B82F6'])
                else:
                    node_trace['marker']['color'] += tuple(['#60A5FA'])

            fig = go.Figure(data=[edge_trace, node_trace], layout=go.Layout(
                title=dict(text=f"Ring {ring_idx} Network", font=dict(color="#0F172A")),
                showlegend=False, hovermode='closest', margin=dict(b=0, l=0, r=0, t=40),
                plot_bgcolor='rgba(255,255,255,0)', paper_bgcolor='rgba(255,255,255,0)',
                hoverlabel=dict(bgcolor="#0B1220", font=dict(color="#FFFFFF", size=13)),
                xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
                yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
                height=620))
            st.plotly_chart(fig, use_container_width=True, key=f"live_graph_ring_{ring_idx}")

        st.write(f"**Accounts in Ring:** {', '.join(ring['accounts'][:10])}")
        st.write(f"**Shared Beneficiaries:** {', '.join(ring['shared_beneficiaries'])}")

        if st.button("🤖 Explain This Ring with AI", key=f"live_graph_ai_button_{ring_idx}"):
            with st.spinner("Generating AI explanation..."):
                beneficiaries_str = ', '.join(ring['shared_beneficiaries'][:5])
                explanation = explainer.explain_ring(ring_idx, ring['size'], beneficiaries_str, ring_risk)
                st.markdown("### 🤖 AI Analysis")
                st.info(explanation)

# ------------------------------------------
# VIEW: RING ANALYSIS
# ------------------------------------------
elif view_mode == "Ring Analysis":
    st.subheader("🔍 Detailed Ring Analysis")
    rings = active_detector.detect_mule_rings()
    
    if rings:
        ring_choices = rings[:20]
        selected_pos = st.selectbox(
            "Select Ring for Analysis",
            options=list(range(len(ring_choices))),
            format_func=lambda idx: f"Ring {ring_choices[idx]['ring_id']} - {ring_choices[idx]['size']} accounts (risk {ring_choices[idx].get('ring_risk_score', 0):.1f})",
            key="ring_analysis_selector",
        )
        ring = ring_choices[selected_pos]
        ring_idx = ring["ring_id"]
        ring_risk = float(ring.get("ring_risk_score", 0.0))
        
        col1, col2, col3 = st.columns(3)
        with col1: st.metric("Ring Size", f"{ring['size']} accounts")
        with col2: st.metric("Shared Beneficiaries", len(ring['shared_beneficiaries']))
        with col3: st.metric("Risk Score", f"{ring_risk:.1f}/100")
        
        st.subheader("📋 Accounts in Ring")
        st.write(", ".join(ring['accounts'][:20]))
        if len(ring['accounts']) > 20: st.info(f"... and {len(ring['accounts']) - 20} more accounts")
        
        st.subheader("💰 Shared Beneficiaries")
        st.write(", ".join(ring['shared_beneficiaries']))
        
        if st.button("🤖 Generate AI Explanation for This Ring", key=f"ring_ai_btn_{ring_idx}"):
            with st.spinner("Analyzing ring pattern..."):
                account_data = {'account_id': f"Ring_{ring_idx}", 'risk_score': ring_risk}
                explanation = explainer.explain_mule_pattern(
                    account_data,
                    ['multiple_accounts', 'shared_beneficiaries', 'coordinated_activity'],
                    ['rapid_transactions', 'near_threshold_amount'],
                    {'size': ring['size'], 'shared_beneficiaries': ring['shared_beneficiaries']},
                )
                st.markdown("### 🤖 AI Analysis")
                st.info(explanation)
        
        if st.button("🎭 Show Likely Victim Scenario", key=f"ring_victim_btn_{ring_idx}"):
            sample_account = ring['accounts'][0]
            show_victim_popup(sample_account)

        ring_export = pd.DataFrame({
            'Ring_ID': [ring['ring_id']] * len(ring['accounts']),
            'Account_ID': ring['accounts'],
            'Risk_Score': [ring_risk] * len(ring['accounts']),
            'Shared_Beneficiaries': [', '.join(ring['shared_beneficiaries'])] * len(ring['accounts']),
            'Ring_Size': [ring['size']] * len(ring['accounts']),
        })
        st.download_button(
            label="📥 Download Ring Data (CSV)",
            data=ring_export.to_csv(index=False),
            file_name=f"Ring_{ring_idx}_Export_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv",
            mime="text/csv",
            key=f"ring_download_btn_{ring_idx}",
        )

# ------------------------------------------
# VIEW: ACCOUNT LOOKUP
# ------------------------------------------
elif view_mode == "Account Lookup":
    st.subheader("🔍 Account Risk Analysis")
    top_ranked = active_detector.get_flagged_accounts(threshold=0)
    example_accounts = [a["account_id"] for a in top_ranked[:15]] or sorted(all_accounts_set)[:15]
    default_example = example_accounts[0] if example_accounts else ""

    pick_col, input_col, button_col = st.columns([2, 3, 1])
    with pick_col:
        picked_account = st.selectbox("Quick-Pick Top Risk Account", [""] + example_accounts, key="lookup_quick_pick")
    with input_col:
        raw_input = st.text_input("Enter Account ID", value=picked_account, placeholder=f"e.g., {default_example}" if default_example else "Enter account ID")
    with button_col:
        st.markdown("<div style='height: 1.75rem;'></div>", unsafe_allow_html=True)
        analyze_clicked = st.button("Analyze", type="primary", use_container_width=True)

    account_id = raw_input.strip()
    if account_id != st.session_state.current_viewed_account:
        st.session_state.current_viewed_account = account_id
        st.session_state.ai_outputs = {}
    
    if account_id and analyze_clicked:
        st.session_state.ai_outputs = {} 
        
    if account_id and account_id in all_accounts_set:
        risk_score = active_detector.calculate_risk_score(account_id)
        repo.upsert_account_risk(account_id, int(round(risk_score)))
        account_row = repo.get_account(account_id) or repo.ensure_account(account_id)
        account_status = account_row.get("status", "ACTIVE")
        cyber_flags = active_detector.detect_cyber_anomalies(account_id)
        fin_flags = active_detector.detect_financial_velocity(account_id)
        
        gnn_active = False
        try:
            from gnn_risk_scorer import get_gnn_risk
            gnn_score = get_gnn_risk(account_id)
            gnn_active = gnn_score >= 0
        except Exception as exc:
            logger.debug("GNN status check skipped: %s", exc)
        
        col1, col2 = st.columns(2)
        
        with col1:
            st.metric("Risk Score", f"{risk_score:.0f}/100")
            if gnn_active:
                st.caption("🧠 AI-Enhanced Scoring Active")
            st.markdown(f"Status: {status_badge(account_status)}", unsafe_allow_html=True)
            if risk_score >= 70:
                st.markdown('<div class="alert-critical">🚨 CRITICAL RISK DETECTED</div>', unsafe_allow_html=True)
            elif risk_score >= 50:
                st.warning("⚠️ HIGH RISK")
            else:
                st.success("✅ LOW RISK")
            if account_status == "FROZEN":
                st.error("Account Frozen - Transactions Blocked")
        
        with col2:
            st.markdown("**Cyber Flags:**")
            if cyber_flags:
                for flag in cyber_flags:
                    st.write(f"- {flag}")
            else:
                st.write("None")
            
            st.markdown("**Financial Flags:**")
            if fin_flags:
                for flag in fin_flags:
                    st.write(f"- {flag}")
            else:
                st.write("None")
        
        st.subheader("⚡ Quick Actions")
        col1, col2, col3 = st.columns(3)
        
        with col1:
            if account_status == "FROZEN":
                if st.button("🔓 Unfreeze Account", use_container_width=True, key="unfreeze_account_btn"):
                    repo.unfreeze_account(account_id, reason="Cleared by dashboard analyst", performed_by="dashboard_user")
                    safe_post_json(
                        f"{backend_base_url}/accounts/{account_id}/unfreeze",
                        payload={"reason": "Cleared by dashboard analyst", "performed_by": "dashboard_user"},
                    )
                    st.toast("Account unfrozen")
                    st.rerun()
            elif risk_score >= 70:
                if st.button("🛑 Freeze Account", use_container_width=True, key="freeze_account_btn"):
                    repo.freeze_account(account_id, reason="High risk account from CyberFin dashboard", performed_by="dashboard_user")
                    safe_post_json(
                        f"{backend_base_url}/accounts/{account_id}/freeze",
                        payload={"reason": "High risk account from CyberFin dashboard", "performed_by": "dashboard_user"},
                    )
                    st.toast("Account frozen")
                    st.rerun()
            else:
                st.button("🛑 Freeze Account", disabled=True, use_container_width=True)
                st.caption("Freeze available only for risk score >= 70")
        
        with col2:
            sar_data = pd.DataFrame([{
                'Account_ID': account_id,
                'Account_Status': account_status,
                'Risk_Score': risk_score,
                'Cyber_Flags': ', '.join(cyber_flags),
                'Financial_Flags': ', '.join(fin_flags),
                'Report_Date': datetime.now(timezone.utc).isoformat(),
            }])
            st.download_button(
                label="📋 Download SAR CSV",
                data=sar_data.to_csv(index=False),
                file_name=f"SAR_{account_id}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv",
                mime="text/csv",
                use_container_width=True,
                key="lookup_sar_download_btn",
            )
            
        with col3:
            if account_status == "FROZEN":
                if st.button("💳 Test Blocked Transaction", use_container_width=True, key="test_blocked_txn_btn"):
                    repo.log_transaction({
                        "txn_id": f"TXN_CHK_{int(datetime.now(timezone.utc).timestamp())}",
                        "from_account": account_id,
                        "to_account": "BEN_CHECK_001",
                        "amount": 1200.0,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "status": "BLOCKED",
                        "risk_score": int(round(risk_score)),
                    })
                    st.error("Transaction blocked: Account is frozen (logged to audit store).")
            else:
                if st.button("📝 Log Customer Outreach", use_container_width=True, key="log_outreach_btn"):
                    repo.log_action(account_id, "CUSTOMER_OUTREACH_LOGGED", "Queued for manual verification call", performed_by="dashboard_user")
                    st.success("Outreach logged to persistent action history (external SMS/email not configured).")

        st.markdown("---")
        
        st.subheader("🤖 AI-Powered Analysis")
        col4, col5 = st.columns(2)
        
        with col4:
            if st.button("📋 Generate SAR Narrative"):
                with st.spinner("Generating..."):
                    st.session_state.ai_outputs['sar'] = explainer.generate_sar_narrative({'account_id': account_id, 'risk_score': risk_score}, cyber_flags, fin_flags)
            if 'sar' in st.session_state.ai_outputs:
                st.info(st.session_state.ai_outputs['sar'])
            
            if st.button("🔍 Investigation Steps"):
                with st.spinner("Generating..."):
                    st.session_state.ai_outputs['investigation'] = explainer.suggest_investigation_steps({'account_id': account_id, 'risk_score': risk_score}, cyber_flags + fin_flags)
            if 'investigation' in st.session_state.ai_outputs:
                st.info(st.session_state.ai_outputs['investigation'])
        
        with col5:
            if st.button("🛡️ Prevention Tips"):
                with st.spinner("Generating..."):
                    st.session_state.ai_outputs['tips'] = explainer.explain_prevention_tips("money_mule")
            if 'tips' in st.session_state.ai_outputs:
                st.info(st.session_state.ai_outputs['tips'])
            
            if st.button("📖 Victim Education Scenario"):
                st.session_state.ai_outputs['victim'] = True
            if st.session_state.ai_outputs.get('victim', False):
                show_victim_popup(account_id)

    elif account_id:
        st.error("Account not found. Please verify the ID.")

# ------------------------------------------
# VIEW: TRANSACTION TEST
# ------------------------------------------
elif view_mode == "Initiate Transaction":
    st.subheader("💳 Initiate Transaction")
    st.markdown("Create a transaction manually and verify **PASS** or **BLOCKED** based on durable account status.")
    ranked_accounts = active_detector.get_flagged_accounts(threshold=0)
    default_from = ranked_accounts[0]["account_id"] if ranked_accounts else (sorted(all_accounts_set)[0] if all_accounts_set else "")

    tx_col1, tx_col2 = st.columns(2)
    with tx_col1:
        tx_from = st.text_input("From Account ID", value=default_from, key="tx_from_input").strip()
    with tx_col2:
        tx_to = st.text_input("To Account ID", value="BEN_TEST_001", key="tx_to_input").strip()

    tx_amount = st.number_input("Amount", min_value=1.0, value=1200.0, step=100.0, key="tx_amount_input")

    if tx_from:
        from_status_response = safe_get_json(f"{backend_base_url}/accounts/{tx_from}/status")
        if from_status_response is not None and from_status_response.status_code < 300:
            from_status_payload = from_status_response.json()
            st.markdown(
                f"Source Account Status: {status_badge(from_status_payload.get('status', 'ACTIVE'))}",
                unsafe_allow_html=True,
            )
        else:
            from_acc = repo.get_account(tx_from)
            if from_acc:
                st.markdown(f"Source Account Status: {status_badge(from_acc.get('status', 'ACTIVE'))}", unsafe_allow_html=True)
            else:
                st.info("Source account not found yet. It will be created automatically on first transaction.")

    if tx_to and tx_to.startswith("ACC_"):
        to_status_response = safe_get_json(f"{backend_base_url}/accounts/{tx_to}/status")
        if to_status_response is not None and to_status_response.status_code < 300:
            to_status_payload = to_status_response.json()
            st.markdown(
                f"Destination Account Status: {status_badge(to_status_payload.get('status', 'ACTIVE'))}",
                unsafe_allow_html=True,
            )
        else:
            to_acc = repo.get_account(tx_to)
            if to_acc:
                st.markdown(f"Destination Account Status: {status_badge(to_acc.get('status', 'ACTIVE'))}", unsafe_allow_html=True)
            else:
                st.info("Destination account not found yet. It will be created automatically on first transaction.")

    if st.button("Create Transaction", key="tx_create_btn", type="primary"):
        response = safe_post_json(
            f"{backend_base_url}/transactions",
            payload={"from_account": tx_from, "to_account": tx_to, "amount": float(tx_amount)},
        )

        if response is None:
            from_rec = repo.get_account(tx_from) or repo.ensure_account(tx_from)
            repo.ensure_account(tx_to)
            is_blocked = from_rec.get("status") == "FROZEN"
            tx_local = {
                "txn_id": f"TXN_LOC_{int(datetime.now(timezone.utc).timestamp() * 1000)}",
                "from_account": tx_from,
                "to_account": tx_to,
                "amount": float(tx_amount),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "BLOCKED" if is_blocked else "APPROVED",
                "risk_score": int(from_rec.get("risk_score", 0)),
            }
            repo.log_transaction(tx_local)
            if is_blocked:
                st.error("BLOCKED (local store): Source account is frozen")
                st.session_state.last_tx_receipt = {"txn": tx_local, "verdict": "BLOCKED"}
            else:
                st.success(f"PASS (local store): Transaction approved ({tx_local['txn_id']})")
                st.session_state.last_tx_receipt = {"txn": tx_local, "verdict": "PASS"}
        elif response.status_code < 300:
            payload = response.json()
            tx = payload.get("transaction", {})
            st.success(f"PASS: Transaction approved ({tx.get('txn_id')})")
            st.session_state.last_tx_receipt = {"txn": tx, "verdict": "PASS"}
        elif response.status_code == 403:
            detail = response.json().get("detail", "Account frozen")
            if isinstance(detail, dict):
                message = detail.get("message", "Account frozen")
                tx = detail.get("transaction", {}) or {}
            else:
                message = str(detail)
                tx = {}
            st.error(f"BLOCKED: {message}")
            blocked_tx = {
                "txn_id": tx.get("txn_id", "N/A"),
                "from_account": tx.get("from_account", tx_from),
                "to_account": tx.get("to_account", tx_to),
                "amount": tx.get("amount", float(tx_amount)),
                "timestamp": tx.get("timestamp", datetime.now(timezone.utc).isoformat()),
                "status": tx.get("status", "BLOCKED"),
            }
            st.session_state.last_tx_receipt = {"txn": blocked_tx, "verdict": "BLOCKED"}
        elif response.status_code == 404:
            detail = response.json().get("detail", "Account not found")
            st.warning(detail)
        else:
            detail = response.text
            st.error(f"Transaction failed: {detail}")

    receipt_payload = st.session_state.get("last_tx_receipt")
    if receipt_payload:
        receipt_tx = receipt_payload.get("txn", {})
        receipt_verdict = receipt_payload.get("verdict", "N/A")
        receipt_pdf = build_receipt_pdf(receipt_tx, receipt_verdict)
        if receipt_pdf:
            st.download_button(
                "Download Receipt (PDF)",
                data=receipt_pdf,
                file_name=f"Receipt_{receipt_tx.get('txn_id', 'transaction')}.pdf",
                mime="application/pdf",
                key="tx_receipt_download_btn",
            )
        else:
            st.info("Install reportlab to enable PDF receipts: pip install reportlab")

    st.markdown("### Transaction Graph (Live)")
    graph_payload, graph_error = fetch_backend_graph()
    if graph_error:
        st.warning(graph_error)
    else:
        render_transaction_graph(graph_payload, "txn_neo4j_graph")

# Footer
st.sidebar.markdown("---")
st.sidebar.markdown("<span style='color: #a0aec0;'>**CyberFin v3.1**</span>", unsafe_allow_html=True)
st.sidebar.markdown("<span style='color: #a0aec0;'>Neo4j Architecture • AI Enhanced</span>", unsafe_allow_html=True)
