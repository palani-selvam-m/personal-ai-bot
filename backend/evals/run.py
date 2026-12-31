"""Asks the real model every question in cases.py, on made-up data. Uses OpenAI credits.

python -m evals.run                                     # every case, 3 times
python -m evals.run --case overdue-count --repeat 1
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from langchain_core.callbacks import get_usage_metadata_callback

from assistant.config import Settings
from assistant.domain.entities.answer import Answer, Message
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.summarise import SummariseReplies
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.sources.own_data import OwnMcp
from evals.cases import CASES, OPTIONS, Case, in_the_app
from evals.sources import FakeGmail, FakeMcp, FakeMemory, FakeOwnData, FakePeople

REPORTS = Path(__file__).parents[1] / "exports" / "evals"  # git-ignored
ALLOWED = (True, True, True)  # to teach, to act and to follow up, like the local user


async def run_case(case: Case, settings: Settings, slots: asyncio.Semaphore) -> dict:
    memory = FakeMemory(case.memories)
    sources = FakeGmail(), FakeMcp(case.down), JevRouter("", "")
    people = FakePeople(case.people, case.leads)
    agent = LangGraphAgent(
        settings, *sources, memory, ask_people=people, user_id=memory.USER,
        own=OwnMcp(FakeOwnData()), **OPTIONS,
    )  # fmt: skip
    async with slots:
        started = time.perf_counter()
        with get_usage_metadata_callback() as usage:
            try:
                history = list(case.history)
                for said in case.first:
                    reply = await agent.ask(said, history, *ALLOWED)
                    history += [Message("user", said), Message("assistant", reply.text)]
                if case.replies:
                    answer = Answer(await SummariseReplies(settings)(case.replies))
                else:
                    seen = in_the_app(history, settings)
                    answer = await agent.ask(case.question, seen, *ALLOWED, bool(case.people))
                known = await memory.all()
                failed = [label for label, check in case.checks if not check(answer)]
                failed += [label for label, check in case.remembers if not check(known)]
                failed += [label for label, check in case.asks if not check(people.asked)]
                result = {
                    "failed": failed,
                    "asked": [asdict(q) for q in people.asked],
                    "said": [m.content for m in history],
                    "remembers": [asdict(m) for m in known],
                    "playbook": answer.playbook,
                    "text": answer.text,
                    "actions": [asdict(a) for a in answer.actions],
                    "jobs": [asdict(j) for j in answer.jobs],
                    "tools_used": answer.tools_used,
                    "warnings": answer.warnings,
                }
            except Exception as error:
                result = {"failed": [f"{type(error).__name__}: {error}"]}
        used = usage.usage_metadata.values()
        return {
            "case": case.name,
            "seconds": round(time.perf_counter() - started, 1),
            "input_tokens": sum(u["input_tokens"] for u in used),
            "output_tokens": sum(u["output_tokens"] for u in used),
            **result,
        }


async def main(names: list[str], repeat: int, parallel: int) -> bool:
    settings = Settings()
    chosen = [c for c in CASES if not names or c.name in names]
    slots = asyncio.Semaphore(parallel)
    results = await asyncio.gather(
        *(run_case(case, settings, slots) for case in chosen for _ in range(repeat))
    )

    for case in chosen:
        runs = [r for r in results if r["case"] == case.name]
        passed = sum(not r["failed"] for r in runs)
        average = sum(r["seconds"] for r in runs) / len(runs)
        print(f"{case.name:28} {passed}/{len(runs)} passed  {average:5.1f}s")
        for problem in dict.fromkeys(p for r in runs for p in r["failed"]):
            times = sum(problem in r["failed"] for r in runs)
            print(f"    failed {times}x: {problem}")

    passed = sum(not r["failed"] for r in results)
    read, written = (sum(r[k] for r in results) for k in ("input_tokens", "output_tokens"))
    print(f"\n{passed}/{len(results)} passed. Tokens: {read:,} in, {written:,} out.")
    REPORTS.mkdir(parents=True, exist_ok=True)
    report = REPORTS / f"{datetime.now():%Y-%m-%d_%H%M%S}.json"
    text = json.dumps(results, indent=2, ensure_ascii=False, default=str)
    report.write_text(text, encoding="utf-8")
    print(f"Answers: {report}")
    return passed == len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", default=[], choices=[c.name for c in CASES])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--parallel", type=int, default=5)
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    ok = asyncio.run(main(options.case, options.repeat, options.parallel))
    sys.exit(0 if ok else 1)
