"""Command-line entry point: run one or more ySense surveys in a persistent Chrome profile.

    python -m app.cli https://www.ysense.com/survey/xxx --persona persona.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlparse

from app.agent import SurveyAgent
from app.browser import persistent_chrome
from app.config import BrowserConfig, DEFAULT_DB_PATH, PacingConfig
from app.executor import Executor
from app.healer import Healer
from app.llm import LLMClient, NullLLM, OpenAICompatLLM, close_llm
from app.observer import Observer
from app.persona import Persona
from app.router import Router
from app.store import Store
from app.ysense import PANEL_URL, YSensePanel, choose_survey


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
    llm = build_llm(use_llm)
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(),
        router=Router(persona, llm=llm),
        executor=Executor(PacingConfig()),
        payout=payout,
        max_pages=max_pages,
    )
    try:
        async with persistent_chrome(config) as context:
            page = context.pages[0] if context.pages else await context.new_page()
            result = await agent.run(page, url, url)
    finally:
        await close_llm(llm)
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


async def run_panel(
    persona: Persona,
    store: Store,
    use_llm: bool,
    payout: float,
    criterion: str,
    max_pages: int,
    max_surveys: int = 3,
    browser_config: BrowserConfig | None = None,
) -> int:
    """Open the member panel, pick surveys and answer them until one completes."""
    config = browser_config or BrowserConfig(headless=False)

    def on_event(kind: str, payload: dict) -> None:
        if kind == "answer":
            note = f" ({payload['note']})" if payload.get("note") else ""
            print(f"  [{payload['lane']}] {payload['prompt'][:70]} -> {payload['value']}{note}")
        elif kind == "state":
            print(f"  estado: {payload['state']}")
        elif kind == "submit":
            print(f"  envío: {payload['ok']} {payload['errors'][:1]}")
        elif kind == "heal":
            print(f"  autocorrección: {payload['action']}")
        elif kind == "login":
            print(f"  {payload.get('message', '')}")
        elif kind == "left_provider":
            print(f"  el proveedor devolvió el navegador al panel: {payload.get('url', '')}")
        elif kind == "repair":
            mark = "reparado" if not payload.get("failed") else "no se pudo registrar"
            print(f"  autocorrección de respuesta ({mark}): {str(payload.get('prompt', ''))[:60]}")

    llm = build_llm(use_llm)
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(),
        router=Router(persona, llm=llm),
        executor=Executor(PacingConfig()),
        payout=payout,
        max_pages=max_pages,
        on_event=on_event,
        healer=Healer(log=lambda message: print(f"  {message}")),
        panel_host=urlparse(PANEL_URL).netloc.lower(),
    )
    exit_code = 2
    try:
        async with persistent_chrome(config) as context:
            page = context.pages[0] if context.pages else await context.new_page()
            panel = YSensePanel(page, log=lambda message: print(message))
            await panel.open_panel()
            if not await panel.is_logged_in():
                print("Inicia sesión en la ventana de Chrome; se espera hasta 10 minutos…")
                signed_in = await panel.request_login(timeout_s=600.0)
                if not signed_in:
                    print("No se pudo iniciar sesión.")
                    return 2
            await panel.open_panel()
            surveys = await panel.list_surveys()
            if not surveys:
                print("El panel no muestra encuestas disponibles.")
                return 2

            tried: set[str] = set()
            for attempt in range(max_surveys):
                target = choose_survey(surveys, criterion, exclude=tried)
                if target is None:
                    print("No quedan encuestas por probar.")
                    break
                tried.add(target.survey_id or target.url)
                print(f"Encuesta elegida: {target.label}")
                agent.payout = payout or target.reward_value
                try:
                    survey_page = await panel.open_survey(target)
                except Exception as exc:
                    print(f"  no se pudo abrir la encuesta: {type(exc).__name__}: {exc}")
                    continue
                if panel._left_panel(getattr(survey_page, "url", "")):
                    print("  el panel no entregó la encuesta; se prueba con otra.")
                    continue
                actual_url = getattr(survey_page, "url", "") or target.url
                print(f"  encuesta abierta en {actual_url}")
                result = await agent.run(survey_page, actual_url, target.label, navigate=False)
                print(
                    json.dumps(
                        {
                            "survey": target.label,
                            "status": result.status.value,
                            "pages_visited": result.pages_visited,
                            "answers": len(result.answers),
                            "captures": result.captures,
                            "duration_ms": result.duration_ms,
                        },
                        ensure_ascii=False,
                    )
                )
                if result.status.value in {"complete", "screen_out", "quota_full"}:
                    exit_code = 0
                    break
                exit_code = 1
    finally:
        await close_llm(llm)
    return exit_code


async def main_async(args: argparse.Namespace, browser_config: BrowserConfig | None = None) -> int:
    persona = load_persona(args.persona)
    with Store(args.db) as store:
        exit_code = 0
        if args.panel:
            exit_code = await run_panel(
                persona=persona,
                store=store,
                use_llm=not args.no_llm,
                payout=args.payout,
                criterion=args.criterion,
                max_pages=args.max_pages,
                max_surveys=args.max_surveys,
                browser_config=browser_config,
            )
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
    parser.add_argument("urls", nargs="*", help="survey URLs to answer")
    parser.add_argument("--panel", action="store_true", help="answer a survey taken from the member panel")
    parser.add_argument("--criterion", default="reward", choices=("reward", "fast", "first"))
    parser.add_argument("--max-surveys", type=int, default=3)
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
