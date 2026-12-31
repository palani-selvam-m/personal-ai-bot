"""Hears from Google Pub/Sub that something changed in a mailbox. It never says what.

Our server fetches these (a "pull" subscription), so it needs no address on the internet, and what
comes while the app is off waits at Google.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from google.cloud import pubsub_v1

from assistant.config import Settings

AGAIN_AFTER = 60  # seconds, for a notification that could not be dealt with, or a lost connection
AT_ONCE = 20
log = logging.getLogger("assistant")


class GmailPush:
    def __init__(
        self,
        settings: Settings,
        heard: Callable[[str], Awaitable[None]],  # with the mail address
        client: Callable[[], pubsub_v1.SubscriberClient] | None = None,
    ) -> None:
        self._subscription = settings.google_pubsub_subscription
        key = settings.google_pubsub_key_file
        self._client = client or (
            lambda: pubsub_v1.SubscriberClient.from_service_account_file(str(key))
        )
        self.configured = bool(settings.google_pubsub_topic and self._subscription and key)
        self._heard = heard
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None

    def open(self) -> None:
        if self.configured:
            self._loop = asyncio.get_running_loop()
            self._task = asyncio.create_task(self._always())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _always(self) -> None:
        while True:
            try:
                await self._listen()
            except Exception as error:  # its text could name the key file
                log.warning("Gmail's announcements stopped: %s", type(error).__name__)
            await asyncio.sleep(AGAIN_AFTER)

    async def _listen(self) -> None:
        client = await asyncio.to_thread(self._client)
        try:
            stream = client.subscribe(
                self._subscription,
                self._on_message,
                flow_control=pubsub_v1.types.FlowControl(max_messages=AT_ONCE),
            )
            try:
                await asyncio.wrap_future(stream)
            finally:
                stream.cancel()
                await asyncio.to_thread(_ended, stream)
        finally:
            await asyncio.to_thread(client.close)

    def _on_message(self, message) -> None:
        """In a thread of Google's library, which must not wait."""
        try:
            work = asyncio.run_coroutine_threadsafe(self._deal_with(message), self._loop)
            work.add_done_callback(lambda done: done.cancelled() or done.exception())
        except RuntimeError:
            pass  # the app is ending. Unanswered, it comes again

    async def _deal_with(self, message) -> None:
        """It is only confirmed once what is new has been saved, or noted for later."""
        try:
            address = json.loads(message.data)["emailAddress"]
        except (ValueError, KeyError, TypeError):
            message.ack()  # not from Gmail, and never will be
            return
        try:
            await self._heard(address)
        except Exception as error:
            log.warning("A Gmail announcement has to wait: %s", type(error).__name__)
            # Refusing it would bring it back at once, again and again.
            message.modify_ack_deadline(AGAIN_AFTER)
            message.drop()
            return
        message.ack()


def _ended(stream) -> None:
    try:
        stream.result(timeout=5)
    except Exception:
        pass  # said by whoever listened
