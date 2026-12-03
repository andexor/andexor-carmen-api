# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Every email goes through notification: it is recorded, sent, and its result stored.
See specs/037-record-email-first/spec.md.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import notify
from core import env_var, logger, update
from records import Values, mailbox
from scoring import Row

# ---- Scheduler and notifications -----------------------------------------------------------------

def scheduler_log(event: str, detail: str) -> None:
    logger.info(json.dumps({"event": f"carmen_scheduler_{event}", "detail": detail[:300]}))


async def notification(
    env: Any,
    provider: notify.Provider,
    kind: str,
    recipient: str,
    subject: str,
    body: str,
    agreement_id: str | None = None,
    since: str | None = None,
    task: Values | None = None,
    holds: tuple[str, tuple[object, ...]] | None = None,
    start: str | None = None,
) -> Row | None:
    """Record one message, send it, and record what happened (specs/037-record-email-first/spec.md).
    Returns the row as it is stored, or None when nothing was sent: with since, a message of the same
    kind, agreement, and subject that was recorded at or after that moment means another run has this one.
    start names the start of a job: only one message of a kind is recorded for it
    (specs/078-audit6-patterns/spec.md).
    holds is a condition and its values: the message is recorded only while it is true.

    The record comes first, as QUEUED, so a message is never sent twice because its record could not
    be stored: with no record nothing is sent, and the caller's step fails and is tried again. A task
    is stored with the record, or not at all. A message that could not be sent is FAILED with the
    reason, and is not tried again. One that stays QUEUED was cut off: the next digest names it.
    """
    # The preview marks its subjects, so its messages are told from production's (specs/029-email-subject-prefix/spec.md).
    subject = notify.subject_line(env_var(env, "EMAIL_SUBJECT_PREFIX"), subject)
    database, row_id = env.DB, str(uuid.uuid4())
    if not mailbox(recipient)[0]:
        # Sent all the same, to the bare address (specs/028-email-names/spec.md, FR-005).
        scheduler_log("no_recipient_name", f"{kind}: the recipient has no name, so the To line shows the address alone")
    # One statement decides and records, so of two runs at the same moment only one sends.
    condition, values = holds or ("1 = 1", ())
    sql = (
        "INSERT INTO notification (id, kind, recipient, subject, body, agreement_id, start_at, status)"
        " SELECT ?, ?, ?, ?, ?, ?, ?, 'QUEUED' WHERE (? IS NULL OR NOT EXISTS"
        " (SELECT 1 FROM notification WHERE kind = ? AND agreement_id IS ? AND created_at >= ? AND subject = ?))"
        " AND (? IS NULL OR NOT EXISTS (SELECT 1 FROM notification WHERE kind = ? AND agreement_id IS ? AND start_at = ?))"
        f" AND {condition} RETURNING *"
    )
    # The same message has the same subject: an alert for another end date of the agreement is another message.
    same = (since, kind, agreement_id, since, subject, start, kind, agreement_id, start)
    statements = [database.prepare(sql).bind(row_id, kind, recipient, subject, body, agreement_id, start, *same, *values)]
    if task:
        given = {column: value for column, value in task.items() if value is not None}
        marks = ", ".join("?" * len(given))
        also = f"INSERT INTO task ({', '.join(given)}) SELECT {marks} WHERE EXISTS (SELECT 1 FROM notification WHERE id = ?)"
        statements.append(database.prepare(also).bind(*given.values(), row_id))
    recorded = (await database.batch(statements))[0]["results"]
    if not recorded:
        scheduler_log("already_recorded", f"{kind}: another run recorded this message, so it is not sent again")
        return None

    outcome: Values = {"status": provider.status}
    try:
        outcome["provider_ref"] = await provider.send(env, recipient, subject, body)
        if provider.status == "SENT":
            outcome["sent_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception as e:
        scheduler_log("send_failed", f"{kind}: {type(e).__name__}: {e}")
        outcome = {"status": "FAILED", "error": f"{type(e).__name__}: {e}"[:300]}
    try:
        return await update(database, "notification", outcome, row_id, stamp=False).first()
    except Exception as e:
        # The message is out, or it failed, and the row still says QUEUED. It is not sent again.
        scheduler_log("record_failed", f"{kind}: the result {outcome['status']} could not be stored: {type(e).__name__}: {e}")
        return recorded[0]
