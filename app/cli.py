"""Command-line entry point: run one or more ySense surveys in a persistent Chrome profile.

    python -m app.cli https://www.ysense.com/survey/xxx --persona persona.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from app.agent import SurveyAgent
from app.browser import persistent_chrome
from app.config import BrowserConfig, DEFAULT_DB_PATH, PacingConfig
from app.executor import Executor
from app.llm import LLMClient, NullLLM, OpenAICompatLLM
from app.observer import Observer
from app.persona import Persona
from app.router import Router
from app.store import Store


def load_persona(path: str | None) -> Persona:
    if not path:
        return Persona()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Persona.from_dict(data)


def build_llm(use_llm: bool) -> LLMClient:
    return OpenAICompatLLM.from_env() if use_llm else NullLLM()


async def run_survey(
    url: str,
    persona: Persona,
    store: Store,
    use_llm: bool,
    payout: float,
    headless: bool,
    max_pages: int,
    browser_config: BrowserConfig | None = None,
) -> int:
    config = browser_config or BrowserConfig(headless=headless)
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(),
        router=Router(persona, llm=build_llm(use_llm)),
        executor=Executor(PacingConfig()),
        payout=payout,
        max_pages=max_pages,
    )
    async with persistent_chrome(config) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        result = await agent.run(page, url, url)
    print(
        json.dumps(
            {
                "url": url,
                "status": result.status.value,
                "pages_visited": result.pages_visited,
                "answers": len(result.answers),
                "captures": result.captures,
                "duration_ms": result.duration_ms,
            },
            ensure_ascii=False,
        )
    )
    return 0 if result.status.value in {"complete", "screen_out", "quota_full"} else 1


async def main_async(args: argparse.Namespace, browser_config: BrowserConfig | None = None) -> int:
    persona = load_persona(args.persona)
    with Store(args.db) as store:
        exit_code = 0
        for url in args.urls:
            exit_code |= await run_survey(
                url=url,
                persona=persona,
                store=store,
                use_llm=not args.no_llm,
                payout=args.payout,
                headless=args.headless,
                max_pages=args.max_pages,
                browser_config=browser_config,
            )
        print(json.dumps({"earnings": store.total_earnings()}, ensure_ascii=False))
    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Answer ySense surveys with a deterministic persona.")
    parser.add_argument("urls", nargs="+", help="survey URLs to answer")
    parser.add_argument("--persona", help="JSON file with the persona profile")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite path")
    parser.add_argument("--payout", type=float, default=0.0, help="earnings per completed survey")
    parser.add_argument("--max-pages", type=int, default=40)
    parser.add_argument("--headless", action="store_true", help="not recommended: ySense may detect it")
    parser.add_argument("--no-llm", action="store_true", help="disable the LLM lane")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
