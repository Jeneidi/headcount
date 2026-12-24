"""Model providers. Each one turns (system, prompt) into a Reply. Nothing else.

Agents get no tools. They return text, and the harness decides what to run. That
keeps every side effect in one place that can be tested without a model.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass
class Reply:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0  # US dollars at list price
    secs: float = 0.0


class Model(Protocol):
    name: str

    def __call__(self, system: str, prompt: str) -> Reply: ...


class ModelError(Exception):
    cost = 0.0  # what the failed tries were billed, as far as the provider said


class ClaudeCLI:
    """Claude Code in print mode, as close to a bare model as a subscription login allows.

    Safe mode matters: without it your own hooks, plugins and CLAUDE.md leak into every agent's
    prompt. What stays is a short note with the account's email, the same for every call, so scan
    logs before you publish them.
    """

    def __init__(self, name: str = "claude-haiku-5-5", timeout: int = 600, tries: int = 4):
        self.name, self.timeout, self.tries = name, timeout, tries

    def __call__(self, system: str, prompt: str) -> Reply:
        cmd = ["claude", "-p", "--model", self.name, "--output-format", "json", "--tools", "",
               "--safe-mode", "--strict-mcp-config", "--disable-slash-commands",
               "--no-session-persistence", "--system-prompt", system]
        error, wasted = "", 0.0  # a failed try can still be billed, and that counts against the budget
        for attempt in range(self.tries):
            start = time.time()
            try:
                with tempfile.TemporaryDirectory() as empty:  # no repo, no CLAUDE.md in reach
                    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                       timeout=self.timeout, cwd=empty)
                d = json.loads(p.stdout[p.stdout.index("{"):])
                bill = d.get("modelUsage", {}).get(self.name, {}).get("costUSD", 0.0)
                if d.get("is_error") or not d.get("result"):
                    wasted += bill
                    raise ModelError(str(d.get("result") or d.get("subtype"))[:300])
                u = d["usage"]
                # the CLI also bills small side calls to other models: count ours only
                mine = d["modelUsage"][self.name]
                return Reply(d["result"],
                             u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"],
                             u["output_tokens"], wasted + mine["costUSD"], time.time() - start)
            except (subprocess.TimeoutExpired, ValueError, KeyError, ModelError) as e:
                error = f"{type(e).__name__}: {e}"
                time.sleep(5 * 2 ** attempt)
        failed = ModelError(error)
        failed.cost = wasted
        raise failed


class AnthropicAPI:
    """Direct Messages API. Needs `pip install anthropic` and ANTHROPIC_API_KEY."""

    def __init__(self, name: str, price_in: float, price_out: float, max_tokens: int = 32000):
        import anthropic  # optional dependency
        self.name, self.max_tokens = name, max_tokens
        self.price = (price_in / 1e6, price_out / 1e6)
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=4)

    def __call__(self, system: str, prompt: str) -> Reply:
        start = time.time()
        with self.client.messages.stream(model=self.name, max_tokens=self.max_tokens, system=system,
                                         messages=[{"role": "user", "content": prompt}]) as s:
            m = s.get_final_message()
        text = "".join(b.text for b in m.content if b.type == "text")
        i, o = m.usage.input_tokens, m.usage.output_tokens
        cost = i * self.price[0] + o * self.price[1]
        if m.stop_reason == "max_tokens":  # its last file is cut in half, and the parser would silently drop it
            cut = ModelError(f"the answer was cut off at {self.max_tokens} tokens: raise max_tokens")
            cut.cost = cost
            raise cut
        return Reply(text, i, o, cost, time.time() - start)


class Scripted:
    """A fake model for tests: a function from (system, prompt) to text."""

    name = "scripted"

    def __init__(self, fn: Callable[[str, str], str]):
        self.fn, self.calls = fn, 0

    def __call__(self, system: str, prompt: str) -> Reply:
        self.calls += 1
        return Reply(self.fn(system, prompt), len(prompt) // 4, 10, 0.001, 0.0)
