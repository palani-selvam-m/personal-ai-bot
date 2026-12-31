import asyncio
from datetime import timedelta

import pytest

from assistant.application.patience import patient, waiting
from assistant.infrastructure.models.chat import Paced

SHORT, LONG = timedelta(seconds=0.2), timedelta(seconds=5)


def test_only_the_wait_for_a_turn_is_left_out():
    async def run():
        pace = Paced(requests_per_second=5, check_every_n_seconds=0.01)
        async with patient(SHORT, LONG):  # both specialists wait at the same time
            await asyncio.gather(*(pace.aacquire() for _ in range(3)))
        with pytest.raises(TimeoutError):
            async with patient(SHORT, LONG):
                with waiting():
                    await asyncio.sleep(0.3)
                await asyncio.sleep(1)

    asyncio.run(run())


def test_it_never_waits_for_ever_and_every_limit_around_it_stands_still():
    async def run():
        with pytest.raises(TimeoutError):
            async with patient(SHORT, SHORT):
                with waiting():
                    await asyncio.sleep(5)
        async with patient(SHORT, LONG), patient(SHORT, LONG):
            with waiting():
                await asyncio.sleep(0.4)
        with waiting():  # under no limit
            pass

    asyncio.run(run())
