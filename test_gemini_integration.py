"""Manual smoke-test script to verify GeminiExplainer integration without leaking credentials."""
import os
from dotenv import load_dotenv

from gemini_explainer import GeminiExplainer

load_dotenv()


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    key_configured = bool(api_key and api_key.lower() != "your_api_key_here")
    print("=" * 60)
    print("GEMINI EXPLAINER INTEGRATION CHECK")
    print("=" * 60)
    print(f"API key configured: {'yes' if key_configured else 'no'}")

    explainer = GeminiExplainer()
    print(f"Mode: {'live (google-genai)' if explainer.api_available else 'deterministic offline fallback'}")

    sample_account = {"account_id": "SAMPLE_ACCOUNT", "risk_score": 82}
    print("\n--- Ring Explanation ---")
    print(explainer.explain_ring(1, 12, "BEN_EX_001, BEN_EX_002", 78))

    print("\n--- Mule Pattern Explanation ---")
    print(explainer.explain_mule_pattern(sample_account, ["malware_detected"], ["rapid_transactions"]))

    print("\n--- SAR Narrative ---")
    print(explainer.generate_sar_narrative(sample_account, ["malware_detected"], ["near_threshold_amount"]))

    print("\n--- Investigation Steps ---")
    print(explainer.suggest_investigation_steps(sample_account, ["malware_detected", "rapid_transactions"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
