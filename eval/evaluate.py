"""
Evaluation harness: runs 50 realistic trading desk queries through the system
and scores them on routing accuracy, answer quality, and latency.

Usage:
  python eval/evaluate.py

Output:
  - eval/results.json  (full results)
  - Summary printed to stdout

Scoring:
  - routing_correct: 1 if the router chose the expected route, else 0
  - has_answer: 1 if the answer is non-empty and not an error, else 0
  - latency: wall-clock seconds per query
"""

import sys
import os
import json
import time
from dotenv import load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from agents.router import TradingDeskRouter

RESULTS_PATH = os.path.join(os.path.dirname(__file__), "results.json")

# ---------------------------------------------------------------------------
# 50 representative trading desk queries
# Each has: question, expected_route, category
# ---------------------------------------------------------------------------

EVAL_QUERIES = [
    # --- SQL: Positions (10) ---
    {"q": "What is our total net delta across all positions?",                       "expected": "sql", "category": "positions"},
    {"q": "Which position has the largest unrealized P&L loss today?",               "expected": "sql", "category": "positions"},
    {"q": "Show me all option positions and their deltas",                            "expected": "sql", "category": "positions"},
    {"q": "What is our NVDA position — how many shares and what is the market value?","expected": "sql", "category": "positions"},
    {"q": "What is our total net DV01 exposure?",                                    "expected": "sql", "category": "positions"},
    {"q": "Which bonds do we hold and what are their DV01s?",                        "expected": "sql", "category": "positions"},
    {"q": "What is the top 5 positions by market value?",                            "expected": "sql", "category": "positions"},
    {"q": "What is our total gross equity exposure?",                                "expected": "sql", "category": "positions"},
    {"q": "What is our net vega across all options?",                                "expected": "sql", "category": "positions"},
    {"q": "Show me all positions where unrealized P&L is negative",                  "expected": "sql", "category": "positions"},

    # --- SQL: Trades (5) ---
    {"q": "Show me all AAPL trades executed today",                                  "expected": "sql", "category": "trades"},
    {"q": "How many BUY trades versus SELL trades did we do today?",                 "expected": "sql", "category": "trades"},
    {"q": "Who was the most active trader today by number of trades?",               "expected": "sql", "category": "trades"},
    {"q": "What is the largest trade by notional executed today?",                   "expected": "sql", "category": "trades"},
    {"q": "Show me today's trades sorted by notional descending",                    "expected": "sql", "category": "trades"},

    # --- SQL: Risk Metrics (5) ---
    {"q": "What is the desk's current VaR at 99% confidence?",                      "expected": "sql", "category": "risk_metrics"},
    {"q": "What is our intraday P&L today?",                                         "expected": "sql", "category": "risk_metrics"},
    {"q": "What was our 10-day VaR yesterday?",                                     "expected": "sql", "category": "risk_metrics"},
    {"q": "Show me our risk metrics for the past 5 trading days",                   "expected": "sql", "category": "risk_metrics"},
    {"q": "What is our expected shortfall today?",                                   "expected": "sql", "category": "risk_metrics"},

    # --- SQL: Limits (5) ---
    {"q": "Which limits are currently in WARNING or BREACH status?",                 "expected": "sql", "category": "limits"},
    {"q": "What is our VaR limit utilization percentage?",                           "expected": "sql", "category": "limits"},
    {"q": "Show me all limits and their current utilization",                        "expected": "sql", "category": "limits"},
    {"q": "How much headroom do we have on the daily loss limit?",                   "expected": "sql", "category": "limits"},
    {"q": "What is the single name concentration limit and how close are we?",       "expected": "sql", "category": "limits"},

    # --- RAG: Policy (8) ---
    {"q": "What is our VaR limit policy and how is VaR calculated?",                "expected": "rag", "category": "policy"},
    {"q": "What happens when we breach a risk limit?",                               "expected": "rag", "category": "policy"},
    {"q": "What is the escalation procedure for a monthly loss limit breach?",       "expected": "rag", "category": "policy"},
    {"q": "What is our single-name concentration limit policy?",                     "expected": "rag", "category": "policy"},
    {"q": "How is expected shortfall different from VaR?",                           "expected": "rag", "category": "policy"},
    {"q": "What does our theta limit policy say?",                                   "expected": "rag", "category": "policy"},
    {"q": "What is the new product approval process?",                               "expected": "rag", "category": "policy"},
    {"q": "Which hedges are pre-approved without risk partner sign-off?",            "expected": "rag", "category": "policy"},

    # --- RAG: Reports & Commentary (7) ---
    {"q": "What are the key risks flagged in today's risk report?",                 "expected": "rag", "category": "report"},
    {"q": "What does the morning commentary say about TSLA earnings?",               "expected": "rag", "category": "report"},
    {"q": "What market events should we watch this week?",                           "expected": "rag", "category": "report"},
    {"q": "What did the scenario analysis say about a tech selloff?",                "expected": "rag", "category": "report"},
    {"q": "What is the estimated P&L impact of an equity crash of 20%?",            "expected": "rag", "category": "report"},
    {"q": "What was said about Fed Powell's speech this week?",                      "expected": "rag", "category": "report"},
    {"q": "What is the GFC repeat scenario and what is the estimated loss?",         "expected": "rag", "category": "report"},

    # --- Hybrid (10) ---
    {"q": "Are we close to our VaR limit based on today's numbers?",                "expected": "hybrid", "category": "hybrid"},
    {"q": "How does our current net delta compare to the limit in our policy?",      "expected": "hybrid", "category": "hybrid"},
    {"q": "Given today's positions, which scenario from the stress test would hurt us most?", "expected": "hybrid", "category": "hybrid"},
    {"q": "Is our NVDA position compliant with the single-name concentration policy?","expected": "hybrid", "category": "hybrid"},
    {"q": "What is our monthly loss limit and how close are we to breaching it?",   "expected": "hybrid", "category": "hybrid"},
    {"q": "Based on the risk report, which WARNING limits should the desk head act on today?", "expected": "hybrid", "category": "hybrid"},
    {"q": "How does today's VaR compare to the limit and what does policy say we must do if we breach?", "expected": "hybrid", "category": "hybrid"},
    {"q": "Given the NVDA market news today, should we be concerned about our concentration?", "expected": "hybrid", "category": "hybrid"},
    {"q": "What is our current DV01 and how does it compare to our interest rate risk policy?", "expected": "hybrid", "category": "hybrid"},
    {"q": "Based on current positions and the equity crash scenario, would we breach our monthly loss limit?", "expected": "hybrid", "category": "hybrid"},
]


def evaluate():
    print("Initializing router (RAG index may build on first run)...")
    router = TradingDeskRouter()

    results = []
    total = len(EVAL_QUERIES)

    print(f"\nRunning {total} queries...\n")
    print(f"{'#':>3}  {'Category':<15} {'Expected':<8} {'Got':<8} {'Correct':<8} {'t(s)':>6}  Question")
    print("-" * 100)

    for i, item in enumerate(EVAL_QUERIES, 1):
        question = item["q"]
        expected_route = item["expected"]
        category = item["category"]

        start = time.time()
        try:
            result = router.query(question)
            elapsed = round(time.time() - start, 2)
            actual_route = result["route"]
            has_answer = bool(result["answer"] and len(result["answer"]) > 20)
            routing_correct = int(actual_route == expected_route)
            error = None
        except Exception as e:
            elapsed = round(time.time() - start, 2)
            actual_route = "error"
            has_answer = False
            routing_correct = 0
            result = {"answer": "", "route": "error", "reason": str(e)}
            error = str(e)

        record = {
            "id": i,
            "question": question,
            "category": category,
            "expected_route": expected_route,
            "actual_route": actual_route,
            "routing_correct": routing_correct,
            "has_answer": int(has_answer),
            "latency": elapsed,
            "answer": result["answer"][:300] if result.get("answer") else "",
            "reason": result.get("reason", ""),
            "error": error,
        }
        results.append(record)

        status = "✓" if routing_correct else "✗"
        print(f"{i:>3}  {category:<15} {expected_route:<8} {actual_route:<8} {status:<8} {elapsed:>6}s  {question[:60]}")

    # ---------------------------------------------------------------------------
    # Summary
    # ---------------------------------------------------------------------------
    print("\n" + "=" * 100)

    routing_acc = sum(r["routing_correct"] for r in results) / total * 100
    answer_rate = sum(r["has_answer"] for r in results) / total * 100
    avg_latency = sum(r["latency"] for r in results) / total
    p95_latency = sorted(r["latency"] for r in results)[int(total * 0.95)]

    print(f"\nOVERALL RESULTS ({total} queries)")
    print(f"  Routing accuracy:  {routing_acc:.1f}%")
    print(f"  Answer rate:       {answer_rate:.1f}%")
    print(f"  Avg latency:       {avg_latency:.2f}s")
    print(f"  P95 latency:       {p95_latency:.2f}s")

    # Per-category breakdown
    categories = sorted(set(r["category"] for r in results))
    print(f"\nPER-CATEGORY BREAKDOWN:")
    print(f"  {'Category':<15} {'N':>4} {'Routing%':>10} {'Ans%':>8} {'Avg(s)':>8}")
    for cat in categories:
        cat_r = [r for r in results if r["category"] == cat]
        n = len(cat_r)
        ra = sum(r["routing_correct"] for r in cat_r) / n * 100
        ans = sum(r["has_answer"] for r in cat_r) / n * 100
        lat = sum(r["latency"] for r in cat_r) / n
        print(f"  {cat:<15} {n:>4} {ra:>9.1f}% {ans:>7.1f}% {lat:>7.2f}s")

    # Save full results
    os.makedirs(os.path.dirname(RESULTS_PATH), exist_ok=True)
    with open(RESULTS_PATH, "w") as f:
        json.dump({
            "summary": {
                "total_queries": total,
                "routing_accuracy_pct": round(routing_acc, 2),
                "answer_rate_pct": round(answer_rate, 2),
                "avg_latency_s": round(avg_latency, 2),
                "p95_latency_s": round(p95_latency, 2),
            },
            "results": results,
        }, f, indent=2)
    print(f"\nFull results saved to: {RESULTS_PATH}")


if __name__ == "__main__":
    evaluate()
