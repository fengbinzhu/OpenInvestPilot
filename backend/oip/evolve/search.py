"""The TradeTGD search of TradeGrad: sample references, write a textual gradient, revise.

It only talks to the model. Checking and backtesting stay with the caller."""

import asyncio
import json
import random
import re

from oip.evolve import prompts

SAMPLE = 3
LARGE = 0.7
WINDOW = 5
BLOCK = re.compile(r"<{3,}\s*SEARCH\n(.*?)\n={3,}\n(.*?)\n?>{3,}\s*REPLACE", re.DOTALL)


class Unusable(ValueError):
    pass


def split(answer):
    """Separate the first sentence from the largest strategy file in an answer."""
    answer = answer.replace("\r\n", "\n")
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)
    files = [
        c
        for c in re.findall(r"```[a-zA-Z]*\n(.*?)\n?```", answer, flags=re.DOTALL)
        if "class " in c
    ]
    return note(answer), max(files, key=len).rstrip() + "\n" if files else None


def note(answer):
    text = re.split(r"```|<{3,}\s*SEARCH", answer, maxsplit=1)[0].strip()
    lines = [x.strip(" *#->") for x in text.splitlines() if x.strip(" *#->")]
    text = lines[0] if lines else ""
    # Drop a closing "Here is the full code:".
    return re.sub(r"(?<=[。.!！])[^。.!！]*[:：]$", "", text)[:200]


def apply(code, answer):
    """Apply every edit that matches. Raise if none of them does."""
    code, done = code.replace("\r\n", "\n"), 0
    for old, new in BLOCK.findall(answer.replace("\r\n", "\n")):
        if old.strip() and old in code:
            code = code.replace(old, new, 1)
            done += 1
    if not done:
        raise Unusable("No edit matched the code")
    return code


def performance(item):
    keep = ("annualized", "max_drawdown", "trades_per_day", "score", "start", "end")
    years = [{k: w[k] for k in keep} for w in item["windows"]]
    return json.dumps({"combined_score": item["score"], "windows": years})


class Search:
    """`items` holds every valid program so far, in order: n, code, score and windows."""

    def __init__(self, ask, rules, goal="", language="Chinese", memory="", seed=None):
        self.ask, self.rules = ask, rules
        self.goal, self.language, self.memory = goal, language, memory
        self.seed = seed

    def sample(self, items, dice):
        """Draw references with probability 1 / rank."""
        pool = sorted(items, key=lambda i: -i["score"])
        chosen = []
        weights = [1 / (r + 1) for r in range(len(pool))]
        while pool and len(chosen) < SAMPLE:
            i = dice.choices(range(len(pool)), weights)[0]
            chosen.append(pool.pop(i))
            weights.pop(i)
        return chosen

    async def remember(self, items):
        summaries = await asyncio.gather(
            *(
                self.ask(
                    prompts.SUMMARY_ROLE,
                    prompts.SUMMARY.format(
                        code=i["code"], performance=i["error"] or performance(i)
                    ),
                )
                for i in items[-WINDOW:]
            )
        )
        self.memory = await self.ask(
            prompts.MEMORY_ROLE,
            prompts.MEMORY.format(
                summaries="\n\n".join(summaries), previous=self.memory or "None"
            ),
        )

    async def step(self, items, n):
        """Return the program to start from, the size of the change and the feedback."""
        dice = random.Random(f"{self.seed}:{n}")
        valid = [i for i in items if not i["error"]] or items[:1]
        if n > 1 and (n - 1) % WINDOW == 0:
            await self.remember(items)
        references = self.sample(valid, dice)
        large = dice.random() < LARGE
        request = (prompts.LARGE if large else prompts.SMALL).replace(
            "{references}",
            "\n\n".join(
                prompts.REFERENCE.format(
                    id=i["n"], code=i["code"], performance=performance(i)
                )
                for i in references
            ),
        )
        if self.goal:
            request += f"\n\n# Direction given by the user\n{self.goal}"
        if self.memory:
            request += f"\n\n# Past Experience\n{self.memory}"
        feedback = await self.ask(prompts.ANALYST + "\n\n" + self.rules, request)
        # Always taking the top scorer would freeze the search around it.
        return dice.choice(references), large, feedback

    async def revise(self, base, large, feedback):
        """Return a short note and the new file."""
        request = prompts.CODE.format(code=base["code"], feedback=feedback)
        if not large:
            form = prompts.EDIT_FORMAT.replace("{language}", self.language)
            answer = await self.ask(
                f"{prompts.EDIT}\n\n{self.rules}\n\n{form}", request
            )
            try:
                return note(answer), apply(base["code"], answer)
            except Unusable:
                pass  # Rewrite the whole file instead of losing the round.
        form = prompts.FULL_FORMAT.replace("{language}", self.language)
        text, code = split(
            await self.ask(f"{prompts.REVISE}\n\n{self.rules}\n\n{form}", request)
        )
        if not code:
            raise Unusable("The answer contained no strategy code")
        return text, code

    async def repair(self, code, error):
        request = prompts.REPAIR.format(code=code, error=error)
        _, fixed = split(await self.ask(prompts.REVISE + "\n\n" + self.rules, request))
        if not fixed:
            raise Unusable("The answer contained no strategy code")
        return fixed
