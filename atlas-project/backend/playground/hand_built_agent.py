"""A small OpenAI-SDK agent loop with tools and an explicit step budget.

Run from the repository root with:
    uv run --with openai --with pydantic backend/playground/hand_built_agent.py
"""

from __future__ import annotations

import ast
import json
import operator
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import AuthenticationError, OpenAI
from pydantic import BaseModel, Field


KB = [
    {
        "id": "vpn-ike-rekey",
        "title": "VPN drops every 10 minutes",
        "text": "The IKE rekey runs every 10 minutes and fails when the home router blocks it. Allow UDP 500 and 4500 on the home router.",
    },
    {
        "id": "vpn-mtu",
        "title": "VPN slow or freezing on home Wi-Fi",
        "text": "Lower the VPN adapter MTU to 1400. If pages still freeze, try 1380.",
    },
    {
        "id": "sla-policy",
        "title": "Support SLA targets",
        "text": "Resolution SLA: P1 4 hours, P2 8 hours, P3 24 hours. The clock pauses while waiting on the customer.",
    },
]
TICKETS = {
    "T-1042": {
        "status": "open",
        "priority": "P2",
        "title": "VPN drops every 10 minutes",
        "opened_min_ago": 200,
        "sla_h": 8,
    },
}
STOP_WORDS = set("a an the is are to for of on in my and or how what why do does i it with by at be can".split())


class SearchKB(BaseModel):
    """Search the knowledge base for support instructions or policy."""

    query: str = Field(min_length=3)


class LookupTickets(BaseModel):
    """Look up a support ticket when the user gives its ticket ID."""

    ticket_id: str = Field(pattern=r"^T-\d{3,6}$")


class Calculator(BaseModel):
    """Calculate an arithmetic expression instead of estimating numbers."""

    expression: str = Field(max_length=100)


def search_kb(query: str) -> str:
    words = {word for word in re.findall(r"[a-z0-9-]+", query.lower()) if word not in STOP_WORDS}
    matches = []
    for article in KB:
        title = set(re.findall(r"[a-z0-9-]+", article["title"].lower()))
        body = set(re.findall(r"[a-z0-9-]+", article["text"].lower()))
        score = 2 * len(words & title) + len(words & body)
        if score:
            matches.append((score, article))
    matches.sort(key=lambda result: result[0], reverse=True)
    if not matches:
        return f"No KB result found for {query!r}."
    return "\n".join(
        f"[{index}] {article['id']}: {article['title']}. {article['text']}"
        for index, (_, article) in enumerate(matches[:3], start=1)
    )


def lookup_tickets(ticket_id: str) -> str:
    ticket = TICKETS.get(ticket_id)
    if ticket is None:
        return f"Ticket {ticket_id} was not found."
    return (
        f"{ticket_id}: {ticket['status']}, {ticket['priority']}, {ticket['title']}; "
        f"opened {ticket['opened_min_ago']} minutes ago; SLA {ticket['sla_h']} hours."
    )


ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def calculator(expression: str) -> str:
    """Parse a restricted arithmetic expression; never execute arbitrary Python."""
    if not expression.strip():
        raise ValueError("Expression is empty.")
    tree = ast.parse(expression, mode="eval")

    def evaluate(node: ast.AST) -> int | float:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in ARITHMETIC:
            return ARITHMETIC[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
                raise ValueError("Exponent is too large.")
            if isinstance(node.op, (ast.Div, ast.Mod)) and right == 0:
                raise ValueError("Division by zero.")
            result = ARITHMETIC[type(node.op)](left, right)
            if isinstance(result, complex) or abs(result) > 1e15:
                raise ValueError("Result is out of range.")
            return result
        raise ValueError("Only numeric arithmetic (+, -, *, /, %, **) is allowed.")

    result = evaluate(tree)
    return str(int(result) if float(result).is_integer() else round(result, 6))


TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search_kb",
            "description": SearchKB.__doc__,
            "parameters": SearchKB.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_tickets",
            "description": LookupTickets.__doc__,
            "parameters": LookupTickets.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": Calculator.__doc__,
            "parameters": Calculator.model_json_schema(),
        },
    },
]
TOOL_FUNCTIONS = {
    "search_kb": search_kb,
    "lookup_tickets": lookup_tickets,
    "calculator": calculator,
}
SYSTEM = (
    "You are Atlas, an IT help-desk agent. Use lookup_tickets for ticket facts, "
    "search_kb for support guidance, and calculator for arithmetic. Never guess. "
    "When you have enough evidence, answer concisely and cite KB results as [n]."
)
GOAL = (
    "For ticket T-1042, find the relevant VPN fix and calculate how many minutes "
    "remain before its SLA expires. Use the ticket, KB, and calculator tools."
)
MAX_MODEL_CALLS = 2


@dataclass
class AgentRun:
    messages: list[dict[str, Any]]
    model_calls: int = 0
    steps: list[str] = field(default_factory=list)
    stop_reason: str | None = None
    answer: str | None = None


def dispatch(name: str, raw_arguments: str) -> str:
    function = TOOL_FUNCTIONS.get(name)
    if function is None:
        return f"Unknown tool {name!r}. Available tools: {', '.join(TOOL_FUNCTIONS)}"
    try:
        args = json.loads(raw_arguments)
        validated = {
            "search_kb": SearchKB,
            "lookup_tickets": LookupTickets,
            "calculator": Calculator,
        }[name].model_validate(args)
        return function(**validated.model_dump())
    except Exception as error:
        return f"Tool error ({type(error).__name__}): {error}"


def fallback(run: AgentRun) -> str:
    evidence = run.steps[-3:]
    details = "\n".join(f"- {item}" for item in evidence) or "- No tool results were available."
    return (
        "I stopped before completing the investigation because the model-call budget was "
        f"exceeded ({run.model_calls}/{MAX_MODEL_CALLS} calls). Partial findings:\n{details}\n"
        "Please retry with a larger budget or have support verify the remaining details."
    )


def run_agent(client: OpenAI) -> AgentRun:
    run = AgentRun(messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": GOAL}])
    while run.model_calls < MAX_MODEL_CALLS:
        response = client.chat.completions.create(
            model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
            messages=run.messages,
            tools=TOOL_SPECS,
            tool_choice="required",
            temperature=0,
        )
        run.model_calls += 1
        message = response.choices[0].message
        if not message.tool_calls:
            run.stop_reason = "final"
            run.answer = message.content or "The model returned an empty answer."
            return run

        run.messages.append(
            {
                "role": "assistant",
                "content": message.content,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {"name": call.function.name, "arguments": call.function.arguments},
                    }
                    for call in message.tool_calls
                ],
            }
        )
        for call in message.tool_calls:
            result = dispatch(call.function.name, call.function.arguments)
            run.steps.append(f"{call.function.name}({call.function.arguments}) -> {result}")
            run.messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    run.stop_reason = "max_steps"
    run.answer = fallback(run)
    return run


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=True)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("Set OPENAI_API_KEY before running this example.", file=sys.stderr)
        return 2

    client = OpenAI(api_key=api_key, base_url=os.getenv("LLM_BASE_URL") or None)
    try:
        run = run_agent(client)
    except AuthenticationError:
        print(
            "Authentication failed. Set OPENAI_API_KEY to a valid API key for the "
            "provider configured by LLM_BASE_URL. Do not use the literal placeholder '...'.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps({
        "goal": GOAL,
        "stop_reason": run.stop_reason,
        "model_calls": run.model_calls,
        "steps": run.steps,
        "answer": run.answer,
    }, indent=2))
    if run.stop_reason == "max_steps":
        print(f"\nBudget exceeded: stop_reason={run.stop_reason}; fallback response returned.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())