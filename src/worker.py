# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""Andexor Carmen API: the Worker entry point. The application is in app.py and the modules it imports; none
imports anything from the Workers runtime at load time, so the unit tests can import them."""

import json
from typing import Any

from workers import asgi

from app import add_facts, app, create_lead, machine_call
from core import logger
from csv_import import process_import
from found_sites import process_found_sites
from proposals import process_proposals
from runs import process_run
from scheduler import run_scheduler
from scores import process_rescore


def field(body: Any, name: str) -> Any:
    """One field of a queue message, or None: a message holds import_id, proposal_agreement_id, rescore, found_sites, or run_id."""
    try:
        return body[name]
    except Exception:  # the message has no such key
        return None


class Default(asgi.entrypoint(app)):
    """Requests go to the FastAPI application. A message on the RUNS queue carries one AI run, one CSV import,
    one proposals job, the rescore job, or the check of the sites one research run found.
    The Cron Trigger runs the scheduler every hour."""

    # The machine methods, for another Worker that calls over a Service Binding: await env.CARMEN.create_lead({...}).
    # See specs/014-machine-methods/spec.md. Only a Worker of this account that binds this one can call them.

    async def create_lead(self, lead: Any) -> dict[str, Any]:
        return await machine_call(getattr(self, "env"), create_lead, lead)

    async def add_facts(self, facts: Any) -> dict[str, Any]:
        return await machine_call(getattr(self, "env"), add_facts, facts)

    async def scheduled(self, *_: Any) -> None:
        await run_scheduler(getattr(self, "env"))  # never raises; see specs/015-scheduler-and-notifications/spec.md

    async def queue(self, batch: Any, *_: Any) -> None:
        env: Any = getattr(self, "env")
        for message in batch.messages:
            # The queue says how often it has delivered a message: only a repeat may take over its own work.
            again = int(getattr(message, "attempts", 1) or 1) > 1
            import_id, agreement_id = field(message.body, "import_id"), field(message.body, "proposal_agreement_id")
            if import_id:
                await process_import(env, str(import_id))
            elif agreement_id:
                run_id = field(message.body, "chosen_run_id")
                chosen = (
                    {"run_id": str(run_id), "test": field(message.body, "test") is True, "by": field(message.body, "by"), "at": field(message.body, "at")}
                    if run_id
                    else None
                )
                await process_proposals(env, str(agreement_id), field(message.body, "fresh") is True, chosen, field(message.body, "at"), again)
            elif field(message.body, "rescore") is True:
                await process_rescore(env, field(message.body, "force") is True, again, str(getattr(message, "id", "")))  # never raises; a job that fails is stopped and reported
            elif found := field(message.body, "found_sites"):
                await process_found_sites(env, str(found), str(getattr(message, "id", "")), again)  # never raises
            elif not (run_id := field(message.body, "run_id")):
                # Only Carmen's own code sends a message, so this is a mistake in a sender. It is said
                # once and the message is dropped: delivering it again would change nothing.
                logger.error(json.dumps({"event": "carmen_queue_message_unknown", "why": "no import_id, proposal_agreement_id, rescore, found_sites, or run_id"}))
            elif not await process_run(env, str(run_id), redelivered=again):
                message.retry()  # the failure could not be recorded: on the next delivery the run is marked interrupted
                continue
            message.ack()
