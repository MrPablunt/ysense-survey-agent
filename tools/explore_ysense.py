"""Explora la estructura real del panel de ySense (DOM + red).

Herramienta de desarrollo; no forma parte de la app.
Uso:  python tools/explore_ysense.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from playwright.async_api import async_playwright  # noqa: E402


async def main() -> None:
    targets = sys.argv[1:] or ["https://www.ysense.com/surveys"]
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(locale="es-MX")
        page = await context.new_page()

        requests: list[str] = []

        def on_response(response):
            url = response.url
            if any(token in url for token in ("/api/", "ajax", "survey", "graphql", ".json")):
                requests.append(f"{response.status} {url}")

        page.on("response", on_response)

        for target in targets:
            print(f"\n===== {target} =====")
            await page.goto(target, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(6000)
            print("URL final:", page.url)
            print("TITLE:", await page.title())

            print("\n-- requests --")
            for item in dict.fromkeys(requests):
                print("  ", item)
            requests.clear()

            print("\n-- inputs/forms --")
            forms = await page.evaluate(
                """() => Array.from(document.querySelectorAll('form')).map(f => ({
                    action: f.action, method: f.method, id: f.id, name: f.name,
                    fields: Array.from(f.querySelectorAll('input,select,textarea')).map(i => ({
                        tag: i.tagName, type: i.type, name: i.name, id: i.id,
                        placeholder: i.placeholder, required: i.required
                    }))
                }))"""
            )
            print(json.dumps(forms, indent=2, ensure_ascii=False)[:3000])

            print("\n-- links con 'survey' o 'login' --")
            links = await page.evaluate(
                """() => Array.from(document.querySelectorAll('a'))
                    .map(a => ({text: (a.innerText||'').trim().slice(0,80), href: a.href}))
                    .filter(l => /survey|login|signin|member|account|balance/i.test(l.href + ' ' + l.text))
                    .slice(0, 40)"""
            )
            print(json.dumps(links, indent=2, ensure_ascii=False)[:4000])

            print("\n-- contenedores de lista --")
            nodes = await page.evaluate(
                """() => {
                  const out = [];
                  document.querySelectorAll('div,ul,section,table').forEach(el => {
                    const cls = (el.className && el.className.toString ? el.className.toString() : '');
                    const id = el.id || '';
                    if (/survey|list|grid|item|card|reward/i.test(cls + ' ' + id)) {
                      out.push({tag: el.tagName, id, cls: cls.slice(0,120),
                                children: el.children.length});
                    }
                  });
                  return out.slice(0, 40);
                }"""
            )
            print(json.dumps(nodes, indent=2, ensure_ascii=False)[:3000])

            print("\n-- texto visible (600 chars) --")
            text = await page.evaluate("() => document.body.innerText.slice(0, 600)")
            print(text)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
