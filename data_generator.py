"""CLI entrypoint to generate CyberFin's adversarial cyber-financial ecosystem."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from cyberfin.db.session import create_db_engine, get_database_url, get_engine
from cyberfin.simulator import AdversarialEcosystemSimulator, export_legacy_csvs


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate CyberFin V2 adversarial AML dataset.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed (default: 42).")
    parser.add_argument("--days", type=int, default=48, help="History window in days (minimum 46, default: 48).")
    parser.add_argument("--db-path", type=str, default=None, help="Optional SQLite file path override.")
    parser.add_argument("--skip-csv", action="store_true", help="Skip exporting backwards-compatible legacy CSVs.")
    parser.add_argument("--no-reset", action="store_true", help="Do not truncate existing DB tables before insert.")
    args = parser.parse_args()

    sim = AdversarialEcosystemSimulator(seed=args.seed, days=args.days)
    sim.generate()

    engine = create_db_engine(get_database_url(args.db_path)) if args.db_path else get_engine()
    summary = sim.persist_to_db(engine=engine, reset=not args.no_reset)

    print("=== CyberFin V2 Adversarial Ecosystem Generated ===")
    print(f"Database URL:        {engine.url}")
    print(f"Seed:                {summary.seed}")
    print(f"Content SHA256:      {summary.content_sha256}")
    print(f"accounts:            {summary.total_accounts}")
    print(f"devices:             {summary.total_devices}")
    print(f"cyber_events:        {summary.total_cyber_events}")
    print(f"transactions:        {summary.total_transactions}")
    print(f"suspect_registry:    {summary.total_suspect_entries}")
    print(f"risk_assessments:    {summary.total_risk_assessments}")
    print(f"mule_rings:          {summary.total_mule_rings}")
    print(f"cases:               {summary.total_cases}")
    print(f"audit_logs:          {summary.total_audit_logs}")
    print(f"Mule ratio:          {summary.mule_ratio * 100:.2f}%")
    print("Typology counts:", json.dumps(summary.typology_counts, indent=2))

    if not args.skip_csv:
        repo_root = Path(__file__).resolve().parent
        c_path, t_path, a_path = export_legacy_csvs(sim, output_dir=repo_root)
        print(f"Exported legacy CSVs: {c_path.name}, {t_path.name}, {a_path.name}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
