"""Microsoft 365 shared mailbox integration contract + mock.

The production adapter would use Microsoft Graph with application permissions
scoped to the shared mailbox (ApplicationAccessPolicy):
  * read:   GET  /users/{mailbox}/mailFolders/inbox/messages?$filter=receivedDateTime ge {ts}
  * draft:  POST /users/{mailbox}/messages/{id}/createReply  (creates a DRAFT in Drafts folder)
            PATCH the draft body/recipients.
  * NEVER:  POST /sendMail or /messages/{id}/send  - not called anywhere; Mail.Send permission not requested.

No live connection exists in this prototype.
"""
from __future__ import annotations

import logging
from typing import Protocol

from ..drafts import DraftOnlyViolation
from ..models import EmailDraft, InboundMessage

log = logging.getLogger(__name__)


class MailboxAdapter(Protocol):
    def fetch_new_messages(self) -> list[InboundMessage]: ...
    def save_draft(self, draft: EmailDraft) -> str: ...


class MockSharedMailbox:
    """In-memory stand-in for the shared sales mailbox."""

    def __init__(self, messages: list[InboundMessage] | None = None):
        self._inbox = list(messages or [])
        self.drafts_folder: list[EmailDraft] = []

    def fetch_new_messages(self) -> list[InboundMessage]:
        msgs, self._inbox = self._inbox, []
        return msgs

    def save_draft(self, draft: EmailDraft) -> str:
        self.drafts_folder.append(draft)
        log.info("Mailbox(mock): saved draft %s to Drafts folder (not sent)", draft.id)
        return draft.id

    def send(self, *_a, **_k) -> None:
        raise DraftOnlyViolation("Sending is disabled: drafts only for the first month.")


class GraphSharedMailbox:  # pragma: no cover - integration-ready skeleton
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, mailbox: str):
        self.mailbox = mailbox
        raise NotImplementedError("Live Microsoft 365 access is not available in the assessment environment.")

    def fetch_new_messages(self) -> list[InboundMessage]:
        raise NotImplementedError

    def save_draft(self, draft: EmailDraft) -> str:
        raise NotImplementedError

    def send(self, *_a, **_k) -> None:
        raise DraftOnlyViolation("Sending is disabled: drafts only for the first month.")
