"""Run the versioned triage prompt against the first five CSV tickets."""

import argparse
import asyncio
import csv
import sys
from itertools import islice
from pathlib import Path
from typing import TextIO

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from openai import AsyncOpenAI

from atlas.llm.cost import Budget
from atlas.llm.provider import OpenAICompatible
from atlas.llm.schemas import TicketSummary
from atlas.llm.settings import LLMSettings
from atlas.llm.structured import call_with_timeout
from atlas.llm.telemetry import RequestTelemetry
from atlas.paths import DATA_DIR

TICKET_LIMIT = 5
PROMPT_VERSIONS = ("v1", "v2", "v3")
DEFAULT_PROMPT_VERSION = "v3"
PROMPT_ENV = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
)


def load_first_tickets(path: Path, limit: int = TICKET_LIMIT) -> list[dict[str, str]]:
    """Read up to ``limit`` tickets from a CSV file."""
    if limit < 1:
        raise ValueError("ticket limit must be at least one")

    with path.open(encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames or not {"id", "title"}.issubset(reader.fieldnames):
            raise ValueError("tickets CSV must contain id and title columns")
        return [dict(row) for row in islice(reader, limit)]


def render_ticket_prompt(ticket: dict[str, str], version: str = DEFAULT_PROMPT_VERSION) -> str:
    """Render a versioned ticket-triage prompt with strict variable checking."""
    if version not in PROMPT_VERSIONS:
        raise ValueError(f"unknown prompt version {version!r}; choose from {PROMPT_VERSIONS}")
    return PROMPT_ENV.get_template(f"ticket_triage/{version}.j2").render(ticket=ticket)


def print_dry_run(
    tickets: list[dict[str, str]], output: TextIO, version: str = DEFAULT_PROMPT_VERSION
) -> None:
    for ticket in tickets:
        print(f"--- Ticket {ticket.get('id', '(unknown)')} | ticket_triage@{version} ---", file=output)
        print(render_ticket_prompt(ticket, version), file=output)


async def run_tickets(
    tickets: list[dict[str, str]], settings: LLMSettings, version: str = DEFAULT_PROMPT_VERSION
) -> None:
    if not settings.api_key:
        raise RuntimeError("Set OPENAI_API_KEY in backend/.env before running model calls")

    client = AsyncOpenAI(
        api_key=settings.api_key,
        base_url=settings.base_url,
        timeout=settings.timeout_seconds,
        max_retries=2,
    )
    llm = OpenAICompatible(client, settings.model)
    try:
        for ticket in tickets:
            messages = [{"role": "user", "content": render_ticket_prompt(ticket, version)}]
            budget = Budget(settings.cost_cap_usd)
            telemetry = RequestTelemetry.start(settings.model)
            telemetry.prompt_version = f"ticket_triage@{version}"
            summary, replies = await call_with_timeout(
                llm,
                messages,
                TicketSummary,
                budget,
                telemetry,
                timeout_seconds=settings.timeout_seconds,
                max_attempts=settings.max_attempts,
                max_output_tokens=settings.max_output_tokens,
            )
            telemetry.latency_ms = sum(reply.latency_ms for reply in replies)
            print(
                f"Ticket {ticket.get('id', '(unknown)')} | "
                f"{summary.severity} / {summary.category}"
            )
            print(summary.model_dump_json(indent=2))
            print(
                f"model={telemetry.model} latency={telemetry.latency_ms}ms "
                f"tokens={telemetry.input_tokens}+{telemetry.output_tokens} "
                f"cost=${telemetry.cost_usd:.6f}\n"
            )
    finally:
        await llm.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DATA_DIR / "tickets.csv")
    parser.add_argument(
        "--prompt-version",
        choices=PROMPT_VERSIONS,
        default=DEFAULT_PROMPT_VERSION,
        help="Jinja prompt version to use (default: v3)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="render prompts without making model calls",
    )
    args = parser.parse_args()
    tickets = load_first_tickets(args.csv)
    if not tickets:
        raise SystemExit(f"No tickets found in {args.csv}")

    if args.dry_run:
        print_dry_run(tickets, output=sys.stdout, version=args.prompt_version)
        return

    asyncio.run(run_tickets(tickets, LLMSettings.from_env(), version=args.prompt_version))


if __name__ == "__main__":
    main()