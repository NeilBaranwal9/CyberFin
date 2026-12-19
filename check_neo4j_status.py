"""Diagnostic check for Neo4j and graph detector configuration."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from detection_engine_neo4j import CyberFinDetectorNeo4j
from graph_database import NEO4J_AVAILABLE


def main() -> int:
    load_dotenv()
    use_neo4j = os.getenv("USE_NEO4J", "false").lower() == "true"
    neo4j_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    neo4j_user = os.getenv("NEO4J_USER", "neo4j")

    print("=" * 60)
    print("NEO4J & GRAPH DATABASE STATUS CHECK")
    print("=" * 60)
    print(f"USE_NEO4J: {use_neo4j}")
    print(f"NEO4J_URI: {neo4j_uri}")
    print(f"NEO4J_USER: {neo4j_user}")
    print(f"Neo4j driver installed: {NEO4J_AVAILABLE}")

    base = Path(__file__).resolve().parent
    cyber_path = base / "cyber_events.csv"
    txn_path = base / "transactions.csv"
    if not cyber_path.exists() or not txn_path.exists():
        print("CSV data files missing; run `python data_generator.py` first.")
        return 1

    cyber_df = pd.read_csv(cyber_path).head(100)
    txn_df = pd.read_csv(txn_path).head(100)

    with CyberFinDetectorNeo4j(cyber_df, txn_df, use_neo4j=use_neo4j) as detector:
        stats = detector.build_graph()
        print(f"Detector DB class: {type(detector.db).__name__}")
        print(f"Database mode: {stats.get('database', 'unknown')}")
        print(f"Nodes: {stats.get('nodes', 0)}")
        print(f"Edges: {stats.get('edges', 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
