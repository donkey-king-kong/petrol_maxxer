"""A short plain-English explanation of the optimiser's result."""

import re

from backend.deepseek import DeepSeekClient

NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")

SYSTEM_PROMPT = (
    "In 2 or 3 short casual sentences, tell a Singapore driver why this petrol pump amount is the best. "
    "Use ONLY the numbers provided, written exactly as given. Do not calculate, round or add any other number. "
    "Plain text only."
)


def numbers_in(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


def explain(facts: dict[str, str], client: DeepSeekClient) -> str:
    prompt = "\n".join(f"{label}: {value}" for label, value in facts.items())
    supplied = numbers_in(prompt)

    def parse(reply: str) -> str:
        if not numbers_in(reply) <= supplied:
            raise ValueError("reply contains a number that was not supplied")
        return reply

    return client.ask(SYSTEM_PROMPT, prompt, parse, json_mode=False)
