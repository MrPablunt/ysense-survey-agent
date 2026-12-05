"""Async Playwright agent for answering ySense surveys.

Modules:
    observer    DOM snapshot + iframe traversal + failure captures
    normalizer  DOM -> typed Question dataclasses
    router      3 lanes: deterministic profile, rules, LLM
    executor    performs answers with gaussian pacing
    classifier  terminal state detection
    store       SQLite persistence (persona, surveys, responses, captures, earnings)
"""

__all__ = [
    "agent",
    "browser",
    "classifier",
    "cli",
    "config",
    "executor",
    "gui",
    "languages",
    "llm",
    "models",
    "normalizer",
    "observer",
    "persona",
    "profile",
    "router",
    "store",
]
