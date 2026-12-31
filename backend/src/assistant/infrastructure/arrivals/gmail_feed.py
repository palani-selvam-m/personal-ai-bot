"""New mail in one Gmail mailbox. Google tells us through Pub/Sub, see gmail_push.py."""

import asyncio
import html
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parseaddr

from googleapiclient.errors import HttpError

from assistant.application.ports.arrivals import Begun, CursorLost, News
from assistant.domain.entities.arrival import Arrival
from assistant.domain.policies.arrivals import AT_ONCE, PREVIEW, gmail_counts
from assistant.infrastructure.sources.gmail import Gmail

INBOX = {"labelIds": ["INBOX"], "labelFilterBehavior": "INCLUDE"}
BATCH = 20  # Gmail refuses more requests at the same time for one mailbox
log = logging.getLogger("assistant")


class GmailFeed:
    def __init__(self, gmail: Gmail, topic: str, lookup: Callable[[str], str]) -> None:
        self._gmail = gmail
        self._topic = topic
        self._lookup = lookup

    @property
    def connected(self) -> bool:
        return bool(self._topic) and self._gmail.connected

    async def begin(self) -> Begun:
        return await asyncio.to_thread(self._begin)

    async def since(self, cursor: str) -> News:
        return await asyncio.to_thread(self._since, cursor)

    async def end(self) -> None:
        await asyncio.to_thread(lambda: self._gmail.service().users().stop(userId="me").execute())

    def _begin(self) -> Begun:
        users = self._gmail.service().users()
        try:
            started = users.watch(userId="me", body={"topicName": self._topic, **INBOX}).execute()
        except HttpError as error:
            log.warning("Gmail refused to announce mail: %s %s", error.status_code, error.reason)
            raise
        address = users.getProfile(userId="me").execute()["emailAddress"]
        return Begun(str(started["historyId"]), self._lookup(address))

    def _since(self, cursor: str) -> News:
        service = self._gmail.service()
        found: dict[str, None] = {}  # in the order they came
        page, latest = "", cursor
        while True:
            more = {"pageToken": page} if page else {}
            try:
                reply = service.users().history().list(
                    userId="me", startHistoryId=cursor, historyTypes=["messageAdded"],
                    labelId="INBOX", maxResults=500, **more,
                ).execute()  # fmt: skip
            except HttpError as error:
                if error.status_code == 404:
                    raise CursorLost from error
                raise
            latest = str(reply.get("historyId", latest))
            for record in reply.get("history", []):
                for added in record.get("messagesAdded", []):
                    message = added["message"]
                    if gmail_counts(message.get("labelIds", ["INBOX"])):
                        found[message["id"]] = None
            page = reply.get("nextPageToken", "")
            if not page:
                break
        messages = self._messages(service, list(found)[-AT_ONCE:])
        # Asked again: it may have been moved or deleted, or sorted into a tab, in the meantime.
        return News(
            [self._arrival(m) for m in messages if gmail_counts(m.get("labelIds", []))], latest
        )

    def _messages(self, service, ids: list[str]) -> list[dict]:
        messages = service.users().messages()

        def details(message_id: str):
            return messages.get(
                userId="me", id=message_id, format="metadata", metadataHeaders=["From", "Subject"]
            )

        read: dict[str, dict | None] = {}

        def keep(message_id: str, message: dict, error: Exception | None) -> None:
            if error is None:
                read[message_id] = message
            elif isinstance(error, HttpError) and error.status_code == 404:
                read[message_id] = None  # deleted already

        for start in range(0, len(ids), BATCH):
            batch = service.new_batch_http_request(callback=keep)
            for message_id in ids[start : start + BATCH]:
                batch.add(details(message_id), request_id=message_id)
            batch.execute()
        # Gmail may refuse part of a batch. If it refuses these too, nothing is skipped: we stay
        # where we were and try again later.
        for message_id in ids:
            if message_id not in read:
                read[message_id] = details(message_id).execute()
        return [message for i in ids if (message := read[i])]

    def _arrival(self, message: dict) -> Arrival:
        headers = {
            h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])
        }
        name, address = parseaddr(headers.get("from", ""))
        return Arrival(
            channel="gmail",
            external_id=message["id"],
            thread_id=message["threadId"],
            kind="mail",
            sender=(name or address or "Unknown")[:200],
            title=(headers.get("subject") or "(no subject)")[:PREVIEW],
            preview=html.unescape(message.get("snippet", ""))[:PREVIEW],
            link=self._gmail.link(message["threadId"]),
            at=datetime.fromtimestamp(int(message["internalDate"]) / 1000, UTC),
        )
