"""
Router / Orchestrator agent.

Decides whether a query should go to:
  - The SQL agent  (structured data: positions, trades, risk metrics, limits)
  - The RAG agent  (unstructured documents: policy, reports, commentary, scenarios)
  - Both agents    (hybrid: questions that need data from the DB + context from docs)

Why classify first?
  Sending every query to both agents is wasteful (2x LLM calls + slower).
  But some questions genuinely need both — e.g., "Are we close to our VaR limit?"
  needs the current VaR from the DB AND the limit policy from the risk policy doc.
  The classifier lets us be precise about routing.
"""

import json
from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic

load_dotenv()
from langchain_core.messages import HumanMessage, SystemMessage

from agents.sql_agent import SQLAgent
from agents.rag_agent import RAGAgent

ROUTER_SYSTEM_PROMPT = """You are a query router for a trading desk AI assistant.

You must classify each user query into one of three categories:

"sql" — The question requires live data from the trading database:
  - Current positions, P&L, Greeks (delta, gamma, vega, theta, DV01)
  - Trade history or specific trades
  - Current risk metric values (VaR, exposure, limits utilization numbers)
  - Market data (prices, volumes, implied vol)
  - Numerical comparisons against current state

"rag" — The question requires information from internal documents:
  - Risk policy definitions, rules, thresholds, escalation procedures
  - Market commentary, strategic views, event calendar
  - Scenario methodology, stress test descriptions
  - Historical narrative context, qualitative analysis

"hybrid" — The question requires BOTH live data AND document context:
  - Questions comparing current values against documented limits
  - Questions asking if we're compliant with a policy
  - Questions linking current P&L to narrative risk reports
  - "Based on the risk report, are we exposed to X?" type questions

Respond with ONLY a JSON object in exactly this format:
{"route": "sql", "reason": "one-sentence explanation"}
or
{"route": "rag", "reason": "one-sentence explanation"}
or
{"route": "hybrid", "reason": "one-sentence explanation"}
"""


class TradingDeskRouter:
    def __init__(self, db_path: str = None, docs_dir: str = None):
        self.llm = ChatAnthropic(
            model="claude-haiku-4-5-20251001",   # fast + cheap for routing decisions
            max_tokens=128,
        )
        # Initialize agents (SQL agent is lightweight; RAG agent builds index on first load)
        self.sql_agent = SQLAgent(db_path) if db_path else SQLAgent()
        self.rag_agent = RAGAgent(docs_dir) if docs_dir else RAGAgent()

    def _classify(self, question: str) -> tuple[str, str]:
        """Returns (route, reason) — 'sql', 'rag', or 'hybrid'."""
        messages = [
            SystemMessage(content=ROUTER_SYSTEM_PROMPT),
            HumanMessage(content=question),
        ]
        response = self.llm.invoke(messages)
        try:
            result = json.loads(response.content.strip())
            return result["route"], result.get("reason", "")
        except (json.JSONDecodeError, KeyError):
            # If the router output can't be parsed, default to hybrid to be safe
            return "hybrid", "Defaulted to hybrid due to classification error."

    def query(self, question: str) -> dict:
        """
        Main entry point. Routes to the appropriate agent(s) and returns a
        unified response dict:
          answer      - final answer text
          route       - 'sql', 'rag', or 'hybrid'
          reason      - why the router chose this route
          sql_result  - dict from SQLAgent (if used), else None
          rag_result  - dict from RAGAgent (if used), else None
        """
        route, reason = self._classify(question)

        sql_result = None
        rag_result = None

        if route == "sql":
            sql_result = self.sql_agent.query(question)
            answer = sql_result["answer"]

        elif route == "rag":
            rag_result = self.rag_agent.query(question)
            answer = rag_result["answer"]

        else:  # hybrid
            # Run both agents and synthesize
            sql_result = self.sql_agent.query(question)
            rag_result = self.rag_agent.query(question)
            answer = self._synthesize_hybrid(question, sql_result, rag_result)

        return {
            "answer": answer,
            "route": route,
            "reason": reason,
            "sql_result": sql_result,
            "rag_result": rag_result,
        }

    def _synthesize_hybrid(self, question: str, sql_result: dict, rag_result: dict) -> str:
        """
        Combine SQL data + RAG document context into a single coherent answer.
        This is the key value-add of the multi-agent approach.
        """
        synthesis_prompt = f"""You are a senior trading desk risk analyst.

A user asked: "{question}"

You have two pieces of information:

=== LIVE DATABASE ANSWER ===
{sql_result['answer']}

(Raw data used):
{json.dumps(sql_result['rows'][:10], indent=2)}

=== DOCUMENT CONTEXT (from risk reports & policy) ===
{rag_result['answer']}

Write a single, unified answer that combines these two sources. Be concrete:
- Use the specific numbers from the database answer
- Reference the policy/report context where relevant
- Highlight any gap between current state and limits/expectations
- Be professional and concise (4–7 sentences)
"""
        messages = [
            SystemMessage(content="You are a senior risk analyst. Write clear, precise, professional answers that integrate quantitative data with qualitative context."),
            HumanMessage(content=synthesis_prompt),
        ]
        llm = ChatAnthropic(model="claude-sonnet-4-6", max_tokens=512)
        response = llm.invoke(messages)
        return response.content.strip()
