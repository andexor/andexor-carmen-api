# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>

"""AI adapters, and what is done with their output. See specs/009-ai-runs/spec.md.

One adapter per AI_PROVIDER code. An adapter has two methods, research and score, and makes plain
HTTP requests: no provider's Software Development Kit (SDK) is used, because one may not load in a
Python Worker. The stub is in specs/009-ai-runs/spec.md, Claude in specs/010-ai-adapter-claude/spec.md,
Workers AI in specs/011-ai-adapter-workers-ai/spec.md, TypeSafe in specs/012-ai-adapter-typesafe/spec.md, and
What makes a model's run fail in specs/072-add-ai-models/spec.md.

Everything a model returns is untrusted. It is cleaned here, by pure functions, before it is stored:
nothing a model says is taken as an instruction, and nothing is applied to a company by a run.
"""

import asyncio
import importlib
import json
import logging
import pathlib
import re
import time
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Protocol, cast

import pages as site
import screens
from evidence import NEGATIVE, POSTS, SOCIAL, is_any_hour, is_claimed, is_recent, news_is_old, of_its_kind, plain, shows_no, stated
from records import BadBody, add_months, fact_key, fact_value, fill, whole_setting
from scoring import Row, points


logger = logging.getLogger("carmen")


USAGE_KEYS = ("input_tokens", "output_tokens", "search_count")


class Spent(Exception):
    """A failure that may have cost something: usage holds the tokens and searches of the replies that came."""

    def __init__(self, message: str, usage: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.usage: dict[str, Any] = usage or {}


class RunError(Spent):
    """The run cannot be carried out. The message is safe to store with the run and show to a user."""


class BadOutput(Spent):
    """The model's output could not be read. The run retries once, then fails."""


class Stopped(asyncio.CancelledError):
    """The run's time limit ended the work (ai.run.timeout_seconds). It is still a cancellation, so the limit works as
    before; usage holds what the replies that had come were paid for, and process_run reads it as the cause of the
    TimeoutError (specs/134-workers-ai-runaway/spec.md)."""

    def __init__(self, usage: dict[str, Any]) -> None:
        super().__init__("stopped by the time limit")
        self.usage = usage


def add_usage(one: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The tokens and searches of two askings together. A count that neither holds stays absent."""
    return {key: (one.get(key) or 0) + (other.get(key) or 0) for key in USAGE_KEYS if key in one or key in other}


@contextmanager
def paying(replies: list[dict[str, Any]], count: Callable[[list[dict[str, Any]]], dict[str, Any]]) -> Generator[None]:
    """A failure after a reply arrived takes the usage of the replies with it: they were paid for."""
    try:
        yield
    except Spent as e:
        if replies:
            e.usage = count(replies)
        raise
    except asyncio.CancelledError as e:
        if replies:
            raise Stopped(count(replies)) from e
        raise


class Adapter(Protocol):
    async def research(self, env: Any, model: Row, company: Row) -> Row:
        """Return {dossier, facts[{key, value, source_url?, notes?, quote?}], input_tokens, output_tokens}. A NO has a
        quote: words of the dossier that show it (evidence.py)."""
        ...

    async def score(self, env: Any, model: Row, criteria: list[Row], material: str) -> Row:
        """Return {answers[{criterion_id, value, probability?, rationale?, quote?}], input_tokens, output_tokens}. A NO has a
        quote: words of the material that show it (evidence.py), or a mark with no_shown, which only a decision model's
        adapter makes."""
        ...


# ---- The stub adapter ----------------------------------------------------------------------------
# Fixed, repeatable results with no outside service, for tests and the preview.


STUB_FINDS_SITES = "found-"  # the stub reports sites the company runs only for a domain that starts with this


def stub_sites(domain: str | None) -> list[Row]:
    """The sites the stub reports for a company whose domain starts with STUB_FINDS_SITES, so that the smoke test sees
    found sites checked (specs/126-properties/spec.md): a name under the company's own domain, a site of its own on
    another domain, and a page on a platform. None for any other company, so no other test gains properties."""
    if not domain or not domain.startswith(STUB_FINDS_SITES):
        return []
    page = domain.split(".", 1)[0]
    return [
        {"key": "company_site", "value": f"https://shop.{domain}", "notes": "Stub fact: its shop"},
        {"key": "company_site", "value": f"https://sister-{domain}", "notes": "Stub fact: a second site"},
        {"key": "company_site", "value": f"https://www.facebook.com/{page}", "notes": "Stub fact: its Facebook page"},
    ]


# What the stub's NOs rest on. It is in every dossier of the stub, so its NOs are held to the rule for every model
# (specs/140-published-evidence/spec.md). Without a dossier it quotes the company's name, which every material holds.
STUB_SAYS = "The stub model gives fixed answers."


STUB_OPENS_BROWSER = "browser-"  # the stub runs a script in the browser only for a domain that starts with this
STUB_PAGE = "<p id=\"said\">Not run</p><script>document.getElementById('said').textContent = ['Made', 'by', 'a', 'script'].join(' ')</script>"


async def stub_browser(env: Any, domain: str | None) -> str:
    """What Cloudflare Browser Run made of a page of the stub's own, for the stub's dossier, so that the smoke test sees
    the binding work and opens no site (specs/146-real-browser/spec.md). Empty for any other company."""
    if not domain or not domain.startswith(STUB_OPENS_BROWSER):
        return ""
    reply = await site.quick_action(env.BROWSER, {"html": STUB_PAGE})
    return f" The browser shows: {site.read(str(reply.get('result')))[0][:100]}."


def stub_research(company: Row) -> Row:
    name = company.get("name") or company.get("domain") or "this company"
    website = company.get("website")
    return {
        "dossier": f"Stub dossier for {name}. {STUB_SAYS} This text is canned: no model wrote it and nothing was looked up.",
        "facts": [
            {"key": "has_website", "value": "YES" if website else "NO", "source_url": website, "notes": "Stub fact", "quote": STUB_SAYS},
            {"key": "employee_count", "value": "12", "notes": "Stub fact"},
            {"key": "geographic_scale", "value": "LOCAL", "notes": "Stub fact"},
            *stub_sites(company.get("domain")),
        ],
        "input_tokens": 0,
        "output_tokens": 0,
    }


def stub_answer(criterion: Row) -> str | None:
    """A repeatable answer of the criterion's type, derived from its id. None when it has no choices."""
    seed = sum(str(criterion["id"]).encode())
    kind = criterion.get("answer_type")
    if kind == "YES_NO":
        return "YES" if seed % 2 == 0 else "NO"
    if kind == "RATING":
        return str(seed % 6)
    if kind == "NUMBER":
        return str(seed % 100)
    if kind == "CHOICE":
        try:
            config: Any = json.loads(criterion.get("config_json") or "{}")
            choices: list[Any] = config.get("choices") or []
            return str(choices[seed % len(choices)]["code"]) if choices else None
        except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
            return None
    return None


def stub_score(criteria: list[Row], material: str = "") -> Row:
    quote = STUB_SAYS if STUB_SAYS in material else next((line[:200] for line in material.split("\n") if line.startswith("name: ")), None)
    answers: list[Row] = []
    for criterion in criteria:
        value = stub_answer(criterion)
        if value is not None:
            seed = sum(str(criterion["id"]).encode())
            answers.append(
                {
                    "criterion_id": criterion["id"],
                    "value": value,
                    "probability": 0.5 + (seed % 50) / 100,
                    "rationale": "Stub answer, derived from the criterion id.",
                    "quote": quote,
                }
            )
    return {"answers": answers, "input_tokens": 0, "output_tokens": 0}


class Stub:
    async def research(self, env: Any, model: Row, company: Row) -> Row:
        canned = stub_research(company)
        return {**canned, "dossier": canned["dossier"] + await stub_browser(env, company.get("domain"))}

    async def score(self, env: Any, model: Row, criteria: list[Row], material: str) -> Row:
        return stub_score(criteria, material)


# ---- Prompts -------------------------------------------------------------------------------------
# Files in src/prompts, so that they can be edited without touching code. A placeholder is {{name}}.

PROMPTS = pathlib.Path(__file__).parent / "prompts"


def render(name: str, **values: str) -> str:
    """The prompt file with its placeholders filled in. A placeholder with no value is an error."""
    try:
        text = (PROMPTS / f"{name}.md").read_text()
    except OSError as e:
        logger.error(json.dumps({"event": "carmen_prompt_error", "prompt": name, "detail": f"{type(e).__name__}: {e}"[:300]}))
        raise RunError(f"The prompt {name} could not be read") from e
    # Text from outside sits between the prompt's tags and is declared to be data. It must not be able
    # to close its tag, so every tag the prompt uses is taken out of every value.
    tags = "|".join(sorted(set(re.findall(r"</(\w+)>", text))))
    try:
        return fill(text, {key: untag(value, tags) for key, value in values.items()})
    except KeyError as e:
        raise RunError(f"The prompt {name} has a placeholder with no value") from e


def today() -> str:
    """The date a research prompt states, in UTC: a model does not know it, and "the last 12 months" needs it."""
    return datetime.now(UTC).date().isoformat()


def dated(day: str) -> str:
    """The date with the start of the periods a research prompt asks about. A model that worked them out by itself took
    March 2024 for the 12 months before December 2026 (specs/138-regular-blog/spec.md, FR-005)."""
    return f"{day}, so the last 12 months began on {add_months(day, -12)}, and the last six months on {add_months(day, -6)}"


def untag(value: str, tags: str) -> str:
    """The value with every opening or closing tag of the given names ("pages|material") disarmed: its
    "<" becomes "(". One pass is enough, because that cannot put a new tag together, and text from
    outside must not decide how long this takes."""
    if not tags:
        return value
    return re.sub(rf"<(?=\s*(?:/\s*)?(?:{tags})\b)", "(", value, flags=re.IGNORECASE)


def company_text(company: Row) -> str:
    """The company as data for a prompt: the same fields a scoring model is given."""
    return "\n".join(f"{column}: {one_line(company[column])}" for column in COMPANY_FACTS if company.get(column) is not None)


# What research also finds about a site whose ownership is not confirmed (specs/126-properties/spec.md, decision 21): one
# line of the prompt's list, or nothing. The facts site_owner_name, site_owner_email, site_owner_phone, and
# site_owner_address hold the answer.
OWNER_TASK = (
    "- who runs the website in the record: research found it, and it is not yet known to be this company's. Give the"
    " business or person the site names as the one who runs it, and the email address, phone number, and physical address"
    " the site gives for them, each with the URL that shows it\n"
)


def owner_task(company: Row) -> str:
    return OWNER_TASK if company.get("property_ownership") == "UNCONFIRMED" else ""


def keys_text(keys: list[Row]) -> str:
    return "\n".join(f"- {row['key']} ({row['value_type']}): {row.get('description') or row.get('label') or ''}" for row in keys)


def criteria_text(criteria: list[Row]) -> str:
    """The criteria as one JSON object per line: id, question, type, and for a choice its codes."""
    lines: list[str] = []
    for criterion in criteria:
        item: Row = {"criterion_id": criterion["id"], "question": criterion["prompt"], "type": criterion["answer_type"]}
        if criterion.get("help"):
            item["help"] = criterion["help"]
        if criterion["answer_type"] == "CHOICE":
            try:
                config: Any = json.loads(criterion.get("config_json") or "{}")
                choices: list[Any] = config.get("choices") or []
                item["choices"] = [{"code": choice["code"], "label": choice.get("label")} for choice in choices]
            except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
                item["choices"] = []
        lines.append(json.dumps(item))
    return "\n".join(lines)


# ---- The Claude adapter --------------------------------------------------------------------------
# The Messages API over plain HTTPS. Research is two requests: one with the web search tool, which
# writes the dossier, and one with no tools, which lists the dossier's facts in a fixed JSON shape.
# They are separate because web search always returns citations, and the API refuses citations
# together with a fixed JSON shape. Scoring is one request with a fixed JSON shape.

CLAUDE_URL = "https://api.anthropic.com/v1/messages"
CLAUDE_VERSION = "2026-10-21"
CLAUDE_MAX_TOKENS = 16000  # thinking counts toward it
# How much Claude thinks and checks. Named in every request, because the default differs by model: high on Sonnet 5.5,
# medium on Sonnet 5.6 and Haiku 5.5 (specs/145-upgrade-sonnet-5-6/spec.md).
CLAUDE_EFFORT = "medium"
WEB_SEARCH_TOOL = "web_search_20260209"
DEFAULT_MAX_SEARCHES = 16  # each search is billed; the setting ai.research.max_searches overrides this
MAX_PAUSES = 3

# post(env, body) sends one request and returns (HTTP status, the response as a dict).
Poster = Callable[[Any, Row], Awaitable[tuple[int, Row]]]
# fetch(url) returns (the address after redirects, the HTML), or a short reason why it cannot be read.
Fetcher = Callable[[str], Awaitable[tuple[str, str] | str]]

_TEXT_OR_NULL = {"anyOf": [{"type": "string"}, {"type": "null"}]}
FACTS_SCHEMA: Row = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "quote": _TEXT_OR_NULL,  # before the value, so that a model looks for the evidence before it answers
                    "value": {"type": "string"},
                    "source_url": _TEXT_OR_NULL,
                    "notes": _TEXT_OR_NULL,
                },
                "required": ["key", "quote", "value", "source_url", "notes"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["facts"],
    "additionalProperties": False,
}
ANSWERS_SCHEMA: Row = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "criterion_id": {"type": "string"},
                    "quote": _TEXT_OR_NULL,
                    "value": {"type": "string"},
                    "probability": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                    "rationale": _TEXT_OR_NULL,
                },
                "required": ["criterion_id", "quote", "value", "probability", "rationale"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


def claude_search_body(model_id: str, prompt: str, max_searches: int) -> Row:
    return {
        "model": model_id,
        "max_tokens": CLAUDE_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
        # "direct": Claude calls the search itself, with no code of its own in between (dynamic filtering). In real runs
        # that code met the search limit and lost every result, and no error block said so (specs/072-add-ai-models/spec.md).
        "tools": [{"type": WEB_SEARCH_TOOL, "name": "web_search", "max_uses": max_searches, "allowed_callers": ["direct"]}],
        "output_config": {"effort": CLAUDE_EFFORT},
    }


def claude_json_body(model_id: str, prompt: str, schema: Row) -> Row:
    return {
        "model": model_id,
        "max_tokens": CLAUDE_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
        "output_config": {"effort": CLAUDE_EFFORT, "format": {"type": "json_schema", "schema": schema}},
    }


def claude_check(status: int, reply: Row) -> None:
    """Raise RunError unless the reply is a complete answer, or BadOutput, which is asked for once more, when
    it does not match the schema. The message is safe to store and show."""
    if status != 200:
        problem: Any = reply.get("error") if isinstance(reply.get("error"), dict) else {}
        # The provider's own message stays in the log. Only its error type is shown.
        logger.error(json.dumps({"event": "carmen_claude_error", "status": status, "detail": str(problem.get("message"))[:500]}))
        raise RunError(f"The Claude API answered {status} ({problem.get('type') or 'no error type'})")
    reason = reply.get("stop_reason")
    if reason == "refusal":
        raise RunError("Claude declined the request")
    if reason == "max_tokens":
        raise RunError("Claude's answer was cut off at the token limit")
    if reason == "schema_enforcement_failed":
        # From Sonnet 5.6 on. What came back can be cut short, so none of it is read. The same request can succeed.
        raise BadOutput("Claude's answer does not match the schema")
    # Only a reason that is known to mean a complete answer, or a pause, counts (specs/078-audit6-patterns/spec.md).
    if reason not in ("end_turn", "stop_sequence", "pause_turn"):
        raise RunError(f"Claude's answer is not complete (stop reason {str(reason)[:60]})")


def claude_text(reply: Row) -> str:
    """The final answer: the text after the last tool block. Text before a search is only a note
    that the model is about to search."""
    parts: list[str] = []
    content: Any = reply.get("content")
    for item in cast(list[Any], content) if isinstance(content, list) else []:
        block: Row = cast(Row, item) if isinstance(item, dict) else {}
        if block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
        elif block.get("type") != "thinking":
            parts = []
    return "".join(parts).strip()


def claude_searches(replies: list[Row]) -> tuple[int, list[str]]:
    """How many web searches gave results, and the error codes of those that failed. The API answers
    200 also when a search fails: the error is a block inside the reply."""
    worked = 0
    errors: list[str] = []
    for reply in replies:
        content: Any = reply.get("content")
        for item in cast(list[Any], content) if isinstance(content, list) else []:
            block: Row = cast(Row, item) if isinstance(item, dict) else {}
            if block.get("type") != "web_search_tool_result":
                continue
            found: Any = block.get("content")
            if isinstance(found, list) and found:
                worked += 1
            elif isinstance(found, dict):
                errors.append(str(cast(Row, found).get("error_code") or "no error code")[:60])
    return worked, errors


def claude_usage(replies: list[Row]) -> Row:
    """Tokens and searches over every request of one run. Cached input tokens are input tokens too."""
    tokens_in = tokens_out = searches = 0
    for reply in replies:
        usage: Any = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            tokens_in += _count(usage.get(key)) or 0
        tokens_out += _count(usage.get("output_tokens")) or 0
        tools: Any = usage.get("server_tool_use") if isinstance(usage.get("server_tool_use"), dict) else {}
        searches += _count(tools.get("web_search_requests")) or 0
    return {"input_tokens": tokens_in, "output_tokens": tokens_out, "search_count": searches}


def json_list(text: str, key: str) -> list[Any]:
    """The list under the key in an answer that was asked for a fixed JSON shape. Raises BadOutput."""
    try:
        data: Any = json.loads(text)
        found: Any = data[key]
    except (ValueError, KeyError, TypeError, RecursionError) as e:
        raise BadOutput(f"the reply is not the JSON that was asked for: {type(e).__name__}") from e
    if not isinstance(found, list):
        raise BadOutput(f"{key} is not a list")
    return cast(list[Any], found)


def claude_json(reply: Row, key: str) -> list[Any]:
    """The list under the key. The JSON is the last text block of a reply that has a schema."""
    content: Any = reply.get("content")
    blocks = [cast(Row, item) for item in cast(list[Any], content) if isinstance(item, dict)] if isinstance(content, list) else []
    texts = [str(block.get("text") or "") for block in blocks if block.get("type") == "text"]
    return json_list(texts[-1] if texts else "", key)


async def research_inputs(env: Any, setting: str, default: int, most: int) -> tuple[str, list[Row], int]:
    """What every research prompt needs: the services on offer, the well-known fact keys, and a
    limit from the setting table, held between 1 and most."""
    try:
        found = await env.DB.batch(
            [
                env.DB.prepare("SELECT name FROM service WHERE active = 1 AND offered = 1 ORDER BY sort_order, name"),
                env.DB.prepare("SELECT key, label, value_type, description FROM enrichment_key WHERE active = 1 ORDER BY sort_order, key"),
                env.DB.prepare("SELECT value FROM setting WHERE key = ?").bind(setting),
            ]
        )
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_research_inputs_error", "setting": setting, "detail": f"{type(e).__name__}: {e}"[:300]}))
        raise RunError("The services, fact keys, and settings for research could not be read") from e
    stored = found[2]["results"]
    wanted = str(stored[0]["value"]) if stored else ""
    limit = min(most, max(1, whole_setting(wanted, default)))
    return ", ".join(row["name"] for row in found[0]["results"]), found[1]["results"], limit


async def read_reply(response: Any, event: str, provider: str) -> tuple[int, Row]:
    """The status and the JSON body of a provider's reply. The status is read first, so that an error
    page that is no JSON keeps it. A successful reply that is no JSON is an error."""
    status = int(response.status)
    try:
        data: Any = await response.json()
    except Exception as e:
        logger.error(json.dumps({"event": event, "detail": f"status {status}, reply not JSON: {type(e).__name__}"}))
        if status == 200:
            raise RunError(f"The {provider} API gave a reply that could not be read") from e
        return status, {}
    return status, cast(Row, data) if isinstance(data, dict) else {}


async def claude_post(env: Any, body: Row) -> tuple[int, Row]:
    """Send one request to the Messages API. The key comes from Secrets Store and goes nowhere else."""
    # Loaded by name: the module exists only inside a Worker.
    workers: Any = importlib.import_module("workers")
    try:
        key = await env.CLAUDE_API_KEY.get()
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_claude_error", "detail": f"no API key: {type(e).__name__}"}))
        raise RunError("The Claude API key is not available to this Worker") from e
    headers = {"x-api-key": str(key), "anthropic-version": CLAUDE_VERSION, "content-type": "application/json"}
    try:
        response: Any = await workers.fetch(CLAUDE_URL, method="POST", headers=headers, body=json.dumps(body))
    except Exception as e:
        # The request did not complete. The key is not part of the detail.
        logger.error(json.dumps({"event": "carmen_claude_error", "detail": f"request failed: {type(e).__name__}"}))
        raise RunError(f"The Claude API could not be reached ({type(e).__name__})") from e
    return await read_reply(response, "carmen_claude_error", "Claude")


class Claude:
    def __init__(self, post: Poster = claude_post) -> None:
        self.post = post

    async def ask(self, env: Any, body: Row, paid: list[Row]) -> list[Row]:
        """Send a request, and send it again while the API pauses a long search turn. Every reply is
        added to paid as it arrives, before it is checked."""
        replies: list[Row] = []
        messages: list[Row] = list(body["messages"])
        for _ in range(MAX_PAUSES + 1):
            status, reply = await self.post(env, {**body, "messages": messages})
            paid.append(reply)
            claude_check(status, reply)
            replies.append(reply)
            if reply.get("stop_reason") != "pause_turn":
                return replies
            # Every paused answer goes back unchanged, in order, and the API carries on from the last.
            messages = [*messages, {"role": "assistant", "content": reply["content"]}]
        raise RunError("Claude paused the search too many times")

    async def find_facts(self, env: Any, model_id: str, dossier: str, keys: list[Row], paid: list[Row]) -> list[Any]:
        """List the dossier's facts. Output that cannot be read is asked for once more: the search is
        the costly part, and it is not repeated for this."""
        body = claude_json_body(model_id, render("facts", dossier=dossier, keys=keys_text(keys)), FACTS_SCHEMA)
        for attempt in (1, 2):
            try:
                replies = await self.ask(env, body, paid)
                return claude_json(replies[-1], "facts")
            except BadOutput:
                if attempt == 2:
                    raise RunError("Claude's list of facts could not be read, twice") from None
        return []

    async def run_research(self, env: Any, model_id: str, company: Row, services: str, keys: list[Row], max_searches: int) -> Row:
        prompt = render("research", services=services, company=company_text(company), max_searches=str(max_searches), today=dated(today()), site_owner=owner_task(company))
        paid: list[Row] = []
        with paying(paid, claude_usage):
            replies = await self.ask(env, claude_search_body(model_id, prompt, max_searches), paid)
            worked, errors = claude_searches(replies)
            if not worked:
                # Without one search that gave results the dossier rests on the model's memory.
                logger.error(json.dumps({"event": "carmen_claude_error", "model": model_id, "step": "web_search", "errors": errors, **claude_usage(replies)}))
                why = f" ({', '.join(sorted(set(errors)))})" if errors else ""
                raise RunError(f"Claude's web search gave no results{why}, so nothing was researched")
            if errors:
                logger.info(json.dumps({"event": "carmen_claude_search_errors", "model": model_id, "worked": worked, "errors": errors}))
            dossier = claude_text(replies[-1])
            if not dossier:
                raise RunError("Claude returned no dossier")
            facts = await self.find_facts(env, model_id, dossier, keys, paid)
            return {"dossier": dossier, "facts": facts, **claude_usage(paid)}

    async def research(self, env: Any, model: Row, company: Row) -> Row:
        services, keys, max_searches = await research_inputs(env, "ai.research.max_searches", DEFAULT_MAX_SEARCHES, 20)
        return await self.run_research(env, model["model_id"], company, services, keys, max_searches)

    async def score(self, env: Any, model: Row, criteria: list[Row], material: str) -> Row:
        prompt = render("scoring", criteria=criteria_text(criteria), material=material)
        paid: list[Row] = []
        with paying(paid, claude_usage):
            replies = await self.ask(env, claude_json_body(model["model_id"], prompt, ANSWERS_SCHEMA), paid)
            return {"answers": claude_json(replies[-1], "answers"), **claude_usage(paid)}


# ---- The Workers AI adapter ----------------------------------------------------------------------
# Open models on the Cloudflare account, through the AI binding. They cannot search the web, so the
# API fetches pages from the company's own website and the model reads them. Research is two
# requests, like Claude's: a dossier in prose, then its facts in a fixed JSON shape.

# Tokens each launch model can hold, from the Workers AI catalog. An unknown model gets the smallest.
WORKERS_AI_CONTEXT = {
    "@cf/openai/gpt-oss-120b": 128_000,
    "@cf/zai-org/glm-5.3": 1_048_576,
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": 24_000,
    "@cf/deepseek-ai/deepseek-v4.1-flash-1017": 1_048_576,
}
SMALLEST_CONTEXT = 24_000
PROMPT_TOKENS = 4_000  # room for the prompt around the pages; a unit test measures the prompt against it
MAX_PAGE_TOKENS = 40_000  # a large context is not filled: input tokens are billed
CHARS_PER_TOKEN = 3  # shortcut: an estimate on the safe side, not a tokenizer; measure if a run is ever refused for length
DEFAULT_MAX_PAGES = 8  # used only when the setting ai.research.max_pages is missing; the setting is the place to change it

# run(env, model id, body) sends one request and returns the reply as a dict.
Runner = Callable[[Any, str, Row], Awaitable[Row]]


def workers_ai_limits(model_id: str) -> tuple[int, int]:
    """(tokens kept for the answer, characters of page text that fit) for a model."""
    context = WORKERS_AI_CONTEXT.get(model_id, SMALLEST_CONTEXT)
    answer = min(CLAUDE_MAX_TOKENS, context // 4)  # a reasoning model's thinking counts as answer tokens
    return answer, min(MAX_PAGE_TOKENS, context - answer - PROMPT_TOKENS) * CHARS_PER_TOKEN


# The first limit of an answer in a JSON shape. The lists of facts measured on 2026-12-22 took 1,300 to 2,500 tokens,
# thinking included. A model that runs on is stopped here, while the run still has time to ask again.
JSON_TOKENS = 8_000
RAN_ON = 200  # this much blank space at the end of an answer that was cut off means that the model ran on


def workers_ai_body(model_id: str, prompt: str, name: str | None = None, schema: Row | None = None) -> Row:
    body: Row = {"messages": [{"role": "user", "content": prompt}], "max_tokens": workers_ai_limits(model_id)[0]}
    if name and schema:
        body["max_tokens"] = min(body["max_tokens"], JSON_TOKENS)
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
    return body


def workers_ai_text(reply: Row) -> str:
    """The answer in a reply. Raises RunError when the model declined or was cut off."""
    found: Any = reply.get("choices")
    choices = cast(list[Any], found) if isinstance(found, list) else []
    first: Row = cast(Row, choices[0]) if choices and isinstance(choices[0], dict) else {}
    message: Any = first.get("message") if isinstance(first.get("message"), dict) else {}
    if message.get("refusal"):
        raise RunError("The model declined the request")
    reason = first.get("finish_reason")
    if reason == "length":
        raise RunError("The model's answer was cut off at the token limit")
    if reason != "stop":
        raise RunError(f"The model's answer is not complete (finish reason {str(reason)[:60]})")
    content = message.get("content")
    return content.strip() if isinstance(content, str) else ""


def cut_off(reply: Row) -> bool:
    """Whether the answer ran into the token limit."""
    found: Any = reply.get("choices")
    choices = cast(list[Any], found) if isinstance(found, list) else []
    return bool(choices) and isinstance(choices[0], dict) and cast(Row, choices[0]).get("finish_reason") == "length"


def ran_on(reply: Row) -> bool:
    """Whether an answer that was cut off ends in blank space. A JSON schema allows any amount of it between two
    values, so a model held to one can write nothing else until the limit. More room does not help such an answer."""
    if not cut_off(reply):
        return False
    message: Any = reply["choices"][0].get("message")
    content: Any = cast(Row, message).get("content") if isinstance(message, dict) else None
    return isinstance(content, str) and len(content) - len(content.rstrip()) >= RAN_ON


def workers_ai_usage(replies: list[Row]) -> Row:
    tokens_in = tokens_out = 0
    for reply in replies:
        usage: Any = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        tokens_in += _count(usage.get("prompt_tokens")) or 0
        tokens_out += _count(usage.get("completion_tokens")) or 0
    return {"input_tokens": tokens_in, "output_tokens": tokens_out}


async def workers_ai_run(env: Any, model_id: str, body: Row) -> Row:
    """Send one request through the AI binding. The Workers runtime converts the body to a
    JavaScript object and returns the reply as a Python dict, as it does for a D1 row."""
    try:
        reply: Any = await env.AI.run(model_id, body)
    except Exception as e:
        # The provider's own message stays in the log.
        logger.error(json.dumps({"event": "carmen_workers_ai_error", "model": model_id, "detail": str(e)[:500]}))
        if "3046" in str(e):  # Workers AI's code for a request that took too long
            raise RunError("Workers AI gave up on the model: it did not answer in time") from e
        raise RunError(f"Workers AI could not run the model ({type(e).__name__})") from e
    return cast(Row, reply) if isinstance(reply, dict) else {}


def related_judge(env: Any, company: Row) -> site.Judge | None:
    """pages.related_links for a company, with the platform rules and the Public Suffix List rows of the hosts its
    pages link to, read from the database (specs/129-related-links/spec.md). None with no database to read, as in a
    unit test of the adapter alone."""
    if getattr(env, "DB", None) is None:
        return None

    async def judge(home: str, seen: list[site.Seen]) -> list[site.Related]:
        database = env.DB
        rules = await screens.rules(database, "PLATFORM_PAGE_HOST", "PLATFORM_SITE_HOST")
        suffixes = await screens.suffixes(database, site.link_hosts(seen))
        return site.related_links(home, company.get("name"), seen, rules, suffixes)

    return judge


def related_facts(related: list[site.Related]) -> list[Row]:
    """A company_site fact for each site the link rules found, which code records, not the model (Ed, 2026-12-21)."""
    return [
        {"key": "company_site", "value": row.site, "source_url": row.source, "notes": "Found by Carmen: a link on the company's own pages that its rules take as the company's."}
        for row in related
    ]


def request_name(body: Row) -> str:
    """What a request asks for: the name of its JSON shape, or the dossier, which is prose."""
    return str(body["response_format"]["json_schema"]["name"]) if "response_format" in body else "dossier"


class WorkersAI:
    def __init__(self, run: Runner = workers_ai_run, fetch: Fetcher = site.fetch_page) -> None:
        self.run = run
        self.fetch = fetch

    async def ask(self, env: Any, model_id: str, body: Row, replies: list[Row]) -> Row:
        """Send a request and add every reply to replies, so that all its tokens are counted. An answer
        that was cut off is asked for once more with twice the room: a model that thinks long can
        use up the first limit before it answers. One that ran on in blank space gets the same room."""
        replies.append(await self.timed(env, model_id, body))
        if ran_on(replies[-1]):
            logger.info(json.dumps({"event": "carmen_workers_ai_ran_on", "model": model_id, "request": request_name(body), "max_tokens": body["max_tokens"]}))
            replies.append(await self.timed(env, model_id, body))
            return replies[-1]
        if cut_off(replies[-1]):
            # The prompt and the answer share the context window, so a small model may have no more room.
            prompt = sum(len(str(message["content"])) for message in body["messages"]) // CHARS_PER_TOKEN
            more = min(body["max_tokens"] * 2, WORKERS_AI_CONTEXT.get(model_id, SMALLEST_CONTEXT) - prompt)
            logger.info(json.dumps({"event": "carmen_workers_ai_cut_off", "model": model_id, "max_tokens": body["max_tokens"], "next": more}))
            if more > body["max_tokens"]:
                replies.append(await self.timed(env, model_id, {**body, "max_tokens": more}))
        return replies[-1]

    async def timed(self, env: Any, model_id: str, body: Row) -> Row:
        """Send one request, and log how long it took and what came back. A failure names the request."""
        name, clock = request_name(body), time.monotonic()
        try:
            reply = await self.run(env, model_id, body)
        except RunError as e:
            raise RunError(f"{e} (the request for the {name})", e.usage) from e
        ms = int((time.monotonic() - clock) * 1000)
        logger.info(json.dumps({"event": "carmen_workers_ai_reply", "model": model_id, "request": name, "ms": ms, "cut_off": cut_off(reply), **workers_ai_usage([reply])}))
        return reply

    async def run_research(self, env: Any, model_id: str, company: Row, services: str, keys: list[Row], max_pages: int) -> Row:
        clock = time.monotonic()
        view = site.browser(env)
        read, skipped, related = await site.read_company_site(company.get("website"), max_pages, self.fetch, related_judge(env, company), view)
        logger.info(json.dumps({"event": "carmen_site_read", "model": model_id, "ms": int((time.monotonic() - clock) * 1000), "pages": len(read), "skipped": len(skipped)}))
        if not read:
            # The reasons are short and safe to show; the details are in the Worker log.
            raise RunError(f"No page of the company's website could be read ({'; '.join(skipped[:3])}). This model cannot search the web")
        text = site.as_text(site.trim(read, workers_ai_limits(model_id)[1]))
        prompt = render("research-pages", services=services, company=company_text(company), pages=text, today=dated(today()), site_owner=owner_task(company))
        replies: list[Row] = []
        with paying(replies, workers_ai_usage):
            dossier = workers_ai_text(await self.ask(env, model_id, workers_ai_body(model_id, prompt), replies))
            if not dossier:
                raise RunError("The model returned no dossier")
            # Unreadable facts are asked for once more. The pages are not fetched again for this.
            body = workers_ai_body(model_id, render("facts", dossier=dossier, keys=keys_text(keys)), "facts", FACTS_SCHEMA)
            for attempt in (1, 2):
                reply = await self.ask(env, model_id, body, replies)
                try:
                    facts = json_list(workers_ai_text(reply), "facts") + related_facts(related)
                    return {"dossier": dossier, "facts": facts, "skipped_pages": skipped, "browser_notes": view.notes if view else [], **workers_ai_usage(replies)}
                except BadOutput:
                    if attempt == 2:
                        raise RunError("The model's list of facts could not be read, twice") from None
        return {}

    async def research(self, env: Any, model: Row, company: Row) -> Row:
        services, keys, max_pages = await research_inputs(env, "ai.research.max_pages", DEFAULT_MAX_PAGES, 20)
        return await self.run_research(env, model["model_id"], company, services, keys, max_pages)

    async def score(self, env: Any, model: Row, criteria: list[Row], material: str) -> Row:
        prompt = render("scoring", criteria=criteria_text(criteria), material=material)
        replies: list[Row] = []
        with paying(replies, workers_ai_usage):
            reply = await self.ask(env, model["model_id"], workers_ai_body(model["model_id"], prompt, "answers", ANSWERS_SCHEMA), replies)
            return {"answers": json_list(workers_ai_text(reply), "answers"), **workers_ai_usage(replies)}


# ---- The TypeSafe adapter ------------------------------------------------------------------------
# Jev is a decision model: it answers typed questions with probabilities and writes no text. It
# scores only. One request carries the material as state and one question per criterion. The model
# gives judgments; what counts as an answer is decided here, in code.

# The U.S. endpoint, never the generic one: api.typesafe.ai picks a region by location and load, and
# api.us.typesafe.ai keeps every request in the United States, at 1.1 times the model's list price
# (specs/121-jev-us-endpoint/spec.md; constitution, principle XII). The price on Jev's row includes it.
TYPESAFE_URL = "https://api.us.typesafe.ai/v1/systemone"

# The wording and the thresholds, in one place. A probability near 0.5 means the material does not
# settle the question, and such a criterion is left unknown, never guessed.
YES_AT = 0.7  # a yes-or-no question is YES at or above this
NO_AT = 0.3  # and NO at or below this
# The companion question. Jev always picks a level for a rating and an option for a choice, even
# when nothing in the material supports one: a pick is not evidence that the question can be
# answered. So every RATING and CHOICE question is sent with a second, yes-or-no question about the
# same criterion, the companion, that asks whether the material can answer it at all. The pick is
# kept only when the companion says yes strongly enough. Otherwise the criterion is left unknown,
# which lowers confidence and never lowers a score.
#
# A YES_NO question has a companion too. Its own probability says how sure Jev is of yes or no, but
# Jev can be sure on thin material, and the companion says whether the material held the evidence.
# A NO counts as a need, and missing evidence shows none: a NO is kept only when the companion says
# yes strongly enough, and is otherwise left unknown with a note. A YES is kept either way, and is
# marked "weak evidence" in its rationale when the companion is low.
ANSWERABLE_AT = 0.7  # a rating, a choice, or a NO is kept when its companion question reaches this
ANSWERABLE = "Is there enough information here to answer this question: {prompt}"
# A YES_NO question has a third one: a decision model quotes nothing, so it is asked whether anything shows the NO. That
# nothing was found shows none (specs/140-published-evidence/spec.md, FR-006). It is held to ANSWERABLE_AT too.
NO_SHOWN = (
    "Does the material state something that the company published, or a fact about the company, that shows that the answer to the question below is no?"
    " That something was not found, not seen, or not mentioned does not show it. The question: {prompt}"
)
# Wherever an answer or a note says "weak evidence", it says this too: Jev does not call anything weak.
WEAK_MEANS = (
    f"Weak is Carmen's rule, not Jev's word: it means that Jev's score, when asked whether there was enough information to answer this question, was below {ANSWERABLE_AT:.2f}, or was missing."
)
# A rating is 0 to 5. Each level is worded so that it makes sense read by itself.
RATING_LEVELS = [
    "Not at all, or the lowest possible",
    "Very little, or very low",
    "A little, or low",
    "A moderate amount, or medium",
    "A lot, or high",
    "Completely, or the highest possible",
]


def material_parts(text: str) -> Row:
    """The text of material() as named parts: company, dossier, facts. An empty part is left out,
    because a model can read an empty part as a signal."""

    def pairs(block: str) -> dict[str, str]:
        return {key: value for key, _, value in (line.partition(": ") for line in block.split("\n")) if value}

    head, found, facts = text.rpartition("\n\nFACTS\n")
    if not found:
        return {"material": text}
    company, _, dossier = head.partition("\n\nDOSSIER\n")
    parts: Row = {"company": pairs(company), "dossier": dossier.strip(), "facts": pairs(facts)}
    return {name: part for name, part in parts.items() if part}


def _choices(criterion: Row) -> dict[str, str]:
    """A choice criterion's codes with their labels. Empty when it has none."""
    try:
        config: Any = json.loads(criterion.get("config_json") or "{}")
        choices: list[Any] = config.get("choices") or []
        return {str(choice["code"]): str(choice.get("label") or choice["code"]) for choice in choices}
    except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
        return {}


def question_text(criterion: Row) -> str:
    """The wording a decision model is asked about a criterion."""
    return str(criterion["prompt"]) + (f" ({criterion['help']})" if criterion.get("help") else "")


def typesafe_questions(criteria: list[Row]) -> Row:
    """One typed question per criterion, named by the criterion's id, a companion question for each
    (see ANSWERABLE_AT), and for a YES_NO question one that asks what shows a NO (NO_SHOWN). A NUMBER criterion is not asked: Jev gives no number, and code takes one from its fact."""
    questions: Row = {}
    for criterion in criteria:
        prompt = question_text(criterion)
        kind = criterion.get("answer_type")
        if kind == "YES_NO":
            questions[criterion["id"]] = {"type": "noul", "instructions": prompt}
        elif kind == "RATING":
            questions[criterion["id"]] = {"type": "score", "instructions": prompt, "criteria": RATING_LEVELS}
        elif kind == "CHOICE" and _choices(criterion):
            questions[criterion["id"]] = {"type": "choice", "instructions": prompt, "criteria": _choices(criterion)}
        else:
            continue
        # The companion question of this criterion: can the material answer it at all?
        # It is named by the criterion's id and ".answerable", and typesafe_answers reads it.
        questions[f"{criterion['id']}.answerable"] = {"type": "noul", "instructions": ANSWERABLE.format(prompt=prompt)}
        if kind == "YES_NO":
            questions[f"{criterion['id']}.no_shown"] = {"type": "noul", "instructions": NO_SHOWN.format(prompt=prompt)}
    return questions


def _chance(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        return None
    return float(value)


def typesafe_answers(criteria: list[Row], replies: Row, parts: Row) -> tuple[list[Row], list[Row]]:
    """(the answers to store, from the model's judgments; the criteria left unknown for a reason that is noted). A criterion that is not settled is left out
    and counts as unknown. A NO on weak evidence, or that nothing published shows, counts as unknown too, and is noted."""
    answers: list[Row] = []
    unknown: list[Row] = []

    def keep(criterion: Row, value: str, probability: float | None, rationale: str, basis: str, evidence: float | None) -> None:
        answer: Row = {"criterion_id": criterion["id"], "value": value, "probability": probability, "rationale": rationale, "basis": basis, "evidence": evidence}
        answers.append(answer)

    # What Jev had to read: with the numbers, this shows a reader whether the research or the question fell short.
    count, length = len(parts.get("facts", {})), len(str(parts.get("dossier") or parts.get("material") or ""))
    had = f"Jev had {count} {'fact' if count == 1 else 'facts'} and {f'a research report of {length:,} characters' if length else 'no research report'}."

    def leave(criterion: Row, reason: str, leaning: str | None, probability: float, answerable: float | None, shown: float | None = None) -> None:
        """Leave a criterion unknown, with why: in parts for a screen, and in words."""
        if answerable is None:
            scored = f"Jev did not score whether there was enough information; {ANSWERABLE_AT:.2f} is needed."
        else:
            scored = f'Asked "is there enough information to answer this?", Jev scored {answerable:.2f}; {ANSWERABLE_AT:.2f} is needed.'
        if reason == "WEAK_EVIDENCE":
            what = f"level {leaning}" if criterion.get("answer_type") == "RATING" else str(leaning)
            said = f"Jev scored {what} ({probability:.2f}) on weak evidence, so this is left unknown. {WEAK_MEANS}"
        elif reason == "NO_EVIDENCE":
            asked = "Jev did not score whether something published shows the NO" if shown is None else f"Asked whether something published shows the NO, Jev scored {shown:.2f}"
            said = f"Jev scored NO ({probability:.2f}), but that nothing was found is never a NO, so this is left unknown. {asked}; {ANSWERABLE_AT:.2f} is needed."
        else:
            said = f"Jev was not sure either way (yes {probability:.2f}), so this is left unknown. YES needs {YES_AT:.2f} or more, and NO {NO_AT:.2f} or less."
        unknown.append(
            {
                "criterion_id": criterion["id"],
                "note": f"{said} {scored} {had}",
                "reason": reason,
                "leaning": leaning,
                "leaning_probability": probability,
                "evidence": answerable,
                "evidence_needed": ANSWERABLE_AT,
                "question": question_text(criterion),
            }
        )

    for criterion in criteria:
        kind = criterion.get("answer_type")
        found: Any = replies.get(criterion["id"])
        reply: Row = cast(Row, found) if isinstance(found, dict) else {}
        if kind == "NUMBER":
            continue  # Jev is not asked a number; code takes it from its fact before any model is asked
        other: Any = replies.get(f"{criterion['id']}.answerable")
        companion: Row = cast(Row, other) if isinstance(other, dict) else {}
        answerable = _chance(companion.get("noul"))
        # What the companion said, for the rationale: Jev writes no reason, so this is the one place
        # where a reader sees that an answer rests on little.
        basis = "STRONG" if answerable is not None and answerable >= ANSWERABLE_AT else "WEAK"
        if answerable is None:
            evidence = f" Weak evidence: {WEAK_MEANS} Jev gave no score."
        elif basis == "WEAK":
            evidence = f" Enough information to answer: {answerable:.2f} (weak evidence). {WEAK_MEANS}"
        else:
            evidence = f" Enough information to answer: {answerable:.2f}."
        if kind == "YES_NO":
            # Settled or not by its own probability. The companion marks a YES, and decides whether a NO is kept.
            yes = _chance(reply.get("noul"))
            if yes is not None and yes >= YES_AT:
                keep(criterion, "YES", yes, f"Jev: yes {yes:.2f}.{evidence}", basis, answerable)
            elif yes is not None and yes <= NO_AT:
                third: Any = replies.get(f"{criterion['id']}.no_shown")
                shown = _chance(cast(Row, third).get("noul")) if isinstance(third, dict) else None
                if answerable is None or answerable < ANSWERABLE_AT:
                    leave(criterion, "WEAK_EVIDENCE", "NO", 1 - yes, answerable)
                elif shown is None or shown < ANSWERABLE_AT:
                    leave(criterion, "NO_EVIDENCE", "NO", 1 - yes, answerable, shown)
                else:
                    keep(criterion, "NO", 1 - yes, f"Jev: no {1 - yes:.2f}.{evidence} Something published shows the NO: {shown:.2f}.", basis, answerable)
            elif yes is not None:
                leave(criterion, "NOT_SURE", None, yes, answerable)
            continue
        # A rating or a choice. Its companion question decides whether the pick is kept: below
        # ANSWERABLE_AT the material does not settle it, and the criterion is left unknown.
        chances: Any = reply.get("probabilities")
        if not isinstance(chances, dict) or not chances:
            continue  # no judgment came back, so there is nothing to note; every judgment that did is in the log
        read = {str(name): _chance(chance) for name, chance in cast(dict[Any, Any], chances).items()}
        if any(chance is None for chance in read.values()):
            continue  # one unreadable chance leaves the pick unknown: a missing number is not zero
        # The most likely level or option. A rating's average is not used: it is pulled to the middle.
        ranked = {name: cast(float, chance) for name, chance in read.items()}
        top = max(ranked, key=lambda name: ranked[name])
        if answerable is None or answerable < ANSWERABLE_AT:
            leave(criterion, "WEAK_EVIDENCE", top, ranked[top], answerable)
            continue
        keep(criterion, top, ranked[top], f"Jev: {'level ' if kind == 'RATING' else ''}{top} at {ranked[top]:.2f}.{evidence}", basis, answerable)
    return answers, unknown


JUDGMENTS_PER_LINE = 16  # a log line is cut at 8,000 characters, so a long reply takes several lines


def log_judgments(model: object, judged: Row) -> None:
    """Every judgment is logged, the unsettled ones included, so that a threshold can be checked later."""
    items = list(judged.items())
    for start in range(0, len(items), JUDGMENTS_PER_LINE):
        part = dict(items[start : start + JUDGMENTS_PER_LINE])
        logger.info(json.dumps({"event": "carmen_typesafe_judgments", "model": model, "answers": part})[:8000])


async def typesafe_post(env: Any, body: Row) -> tuple[int, Row]:
    """Send one request to TypeSafe. The key comes from Secrets Store and goes nowhere else."""
    # Loaded by name: the module exists only inside a Worker.
    workers: Any = importlib.import_module("workers")
    try:
        key = await env.TYPESAFE_API_KEY.get()
    except Exception as e:
        logger.error(json.dumps({"event": "carmen_typesafe_error", "detail": f"no API key: {type(e).__name__}"}))
        raise RunError("The TypeSafe API key is not available to this Worker") from e
    headers = {"authorization": f"Bearer {key}", "content-type": "application/json"}
    try:
        response: Any = await workers.fetch(TYPESAFE_URL, method="POST", headers=headers, body=json.dumps(body))
    except Exception as e:
        # The request did not complete. The key is not part of the detail.
        logger.error(json.dumps({"event": "carmen_typesafe_error", "detail": f"request failed: {type(e).__name__}"}))
        raise RunError(f"The TypeSafe API could not be reached ({type(e).__name__})") from e
    return await read_reply(response, "carmen_typesafe_error", "TypeSafe")


class TypeSafe:
    def __init__(self, post: Poster = typesafe_post) -> None:
        self.post = post

    async def research(self, env: Any, model: Row, company: Row) -> Row:
        raise RunError("This model answers questions and cannot research")

    async def score(self, env: Any, model: Row, criteria: list[Row], material: str) -> Row:
        parts = material_parts(material)
        questions = typesafe_questions(criteria)
        tokens: Row = {"input_tokens": 0, "output_tokens": 0}
        judged: Row = {}
        if questions:
            status, reply = await self.post(env, {"model": model["model_id"], "state": parts, "questions": questions})
            if status != 200:
                # The provider's own message stays in the log. A failed call is an error, never an answer.
                logger.error(json.dumps({"event": "carmen_typesafe_error", "status": status, "detail": json.dumps(reply.get("detail"))[:500]}))
                limited = " (too many requests; try again later)" if status == 429 else ""
                raise RunError(f"The TypeSafe API answered {status}{limited}")
            usage: Any = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
            tokens = {"input_tokens": _count(usage.get("input_tokens")) or 0, "output_tokens": _count(usage.get("output_tokens")) or 0}
            found: Any = reply.get("answers")
            if not isinstance(found, dict):
                raise BadOutput("the reply has no answers", dict(tokens))
            judged = cast(Row, found)
            log_judgments(reply.get("model"), judged)
            # The reply names the version that answered. It is the pinned one: see specs/027-pin-jev-version/spec.md.
            tokens["model_id_used"] = _text(reply.get("model"), 200)
        answers, unknown = typesafe_answers(criteria, judged, parts)
        if questions and not answers and not unknown:
            raise RunError("Jev's reply holds no judgment that can be read", {key: tokens[key] for key in ("input_tokens", "output_tokens")})
        # Kept apart from the answers: a model's own output can never say what an answer rests on.
        marks = {answer["criterion_id"]: {"basis": answer["basis"], "evidence": answer["evidence"], "evidence_needed": ANSWERABLE_AT} for answer in answers}
        return {"answers": answers, "marks": marks, "unknown": unknown, **tokens}


# The providers that can run. A model of any other provider cannot start a run.
ADAPTERS: dict[str, Adapter] = {"STUB": Stub(), "CLAUDE": Claude(), "WORKERS_AI": WorkersAI(), "TYPESAFE": TypeSafe()}


def model_problem(model: Row) -> str | None:
    """Why this code cannot run a model, in words that are safe to show, or None. A Workers AI model
    needs its context window here: without it the pages are cut for the smallest model."""
    if model.get("provider") not in ADAPTERS:
        return "the provider has no adapter"
    if model.get("provider") == "WORKERS_AI" and model.get("model_id") not in WORKERS_AI_CONTEXT:
        return "this Workers AI model has no context size in the code"
    if model.get("provider") == "TYPESAFE" and model.get("can_research"):
        return "this provider only scores"
    if model.get("provider") == "WORKERS_AI" and model.get("web_search"):
        return "this provider has no web search"
    return None


# ---- Cleaning what a model returns ---------------------------------------------------------------


def _text(value: object, limit: int) -> str | None:
    """Text from a model, trimmed and cut to a length. Anything that is not text or a number is dropped."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return str(value).strip()[:limit] or None


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _web_address(value: object) -> str | None:
    """A source that a screen may link to: a web address, never another scheme."""
    text = _text(value, 2000)
    return text if text and text.lower().startswith(("http://", "https://")) else None


def quoted(said: str | None, quote: object) -> str:
    """What a model said about a NO, with the words that show it, which a person then reads too."""
    words = one_line(quote).strip(" \"")
    return said if said and plain(words) in plain(said) else f'{said or ""} The evidence: "{words}"'.strip()


NO_VALUE = ("not provided", "not found", "not available", "not specified", "not stated", "not mentioned", "unknown", "n/a", "none", "null")


# The keys whose NO rests on a date that research found: a news page whose newest item is old. The key's description asks
# for that date, so a NO that names none rests on nothing found, and one beside a newer item is wrong
# (specs/139-recent-announcements/spec.md, FR-012; specs/140-published-evidence/spec.md, FR-004).
DATED_NO = frozenset({"recent_announcements"})


def no_is_shown(key: object, quote: object, said: object, read: list[str]) -> bool:
    """Whether a model's NO for a fact key, or for the question tied to it, rests on evidence. said is what the model wrote
    about it, and read is evidence.stated() of what it read."""
    return shows_no(quote, read) and of_its_kind(key, quote) and (key not in DATED_NO or news_is_old(f"{said or ''}\n{quote}", read, add_months(today(), -12)))


# The keys whose YES needs a post of the last months, and how many. A model that gets the arithmetic wrong calls a post of
# 13 months ago recent (specs/140-published-evidence/spec.md, FR-013).
RECENT_YES = {"regular_blog": 6, "recent_announcements": 12, "social_media_active": 3}


def yes_lacks(key: object, value: str, source: object) -> str | None:
    """What a YES for this fact key needs and what was read does not state, or None when the YES may stand. The dates that
    dated() puts in the prompt do not count for a recent post, because a report can repeat them."""
    if not isinstance(key, str) or value.upper() != "YES":
        return None
    if key in RECENT_YES:
        given = (add_months(today(), -12), add_months(today(), -6))
        social = key == "social_media_active"
        if not is_recent(source, add_months(today(), -RECENT_YES[key]), today(), given, SOCIAL if social else POSTS):
            return f"no {'social media post' if social else 'post or news item'} dated in the last {RECENT_YES[key]} months"
    if key == "phone_answered_any_hour" and not is_any_hour(source):
        return "no statement that calls are answered at any hour, on every day"
    if key == "google_business_profile" and not is_claimed(source):
        return "no statement that the listing on Google Maps is claimed"
    return None


def clean_facts(raw: object, key_types: dict[str, str], dossier: object) -> list[Row]:
    """The facts a research run proposed, in the stored form. A fact with no key or value is dropped,
    and so is a date that is not understood. key_types maps a well-known key to its value type. A NO, of any
    key, is dropped unless its quote stands in the dossier and says more than that nothing was found
    (specs/140-published-evidence/spec.md); its notes then keep the quote. A key in DATED_NO needs an old date too,
    and a YES what yes_lacks asks for."""
    facts: list[Row] = []
    read = stated(dossier)
    for item in cast(list[Any], raw) if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        fact = cast(Row, item)
        key = fact_key(_text(fact.get("key"), 100) or "")
        value = _text(fact.get("value"), 2000)
        # A model that has nothing to say sometimes says so in the value. That is not a fact.
        if not key or value is None or value.lower().strip(" .") in NO_VALUE:
            continue
        try:
            value = fact_value(value, key_types.get(key))
        except BadBody:
            continue
        notes = _text(fact.get("notes"), 2000)
        if value.upper() in NEGATIVE:
            quote = fact.get("quote")
            if not no_is_shown(key, quote, notes, read):
                logger.info(json.dumps({"event": "carmen_no_without_evidence", "key": key, "quote": str(quote)[:200], "notes": (notes or "")[:200]}))
                continue
            notes = quoted(notes, quote)
        elif lacks := yes_lacks(key, value, dossier):
            logger.info(json.dumps({"event": "carmen_yes_without_evidence", "key": key, "lacks": lacks, "notes": (notes or "")[:200]}))
            continue
        facts.append(
            {
                "key": key,
                "value": value,
                "source_url": _web_address(fact.get("source_url")),
                "notes": notes,
            }
        )
    return facts


def clean_answers(raw: object, criteria: list[Row]) -> tuple[list[Row], int]:
    """The answers a scoring run gave, with their points, and how many were dropped.

    An answer is dropped when its criterion is not a text, does not exist, or is retired, when its value does not
    suit the criterion's type, or when the criterion was already answered in this output.
    """
    in_use = {criterion["id"]: criterion for criterion in criteria if criterion.get("active", 1)}
    answers: dict[str, Row] = {}
    dropped = 0
    for item in cast(list[Any], raw) if isinstance(raw, list) else []:
        answer: Row = cast(Row, item) if isinstance(item, dict) else {}
        given = answer.get("criterion_id")
        # A model may put a list or an object here. That cannot be looked up, so the answer is dropped.
        criterion = in_use.get(given) if isinstance(given, str) else None
        value = _text(answer.get("value"), 200)
        if criterion is None or value is None or criterion["id"] in answers:
            dropped += 1
            continue
        value = value.upper() if criterion["answer_type"] == "YES_NO" else value
        earned = points(criterion, value)
        if earned is None:
            dropped += 1
            continue
        probability = answer.get("probability")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not 0 <= probability <= 1:
            probability = None
        answers[criterion["id"]] = {
            "criterion_id": criterion["id"],
            "value": value,
            "points": earned,
            "probability": probability,
            "rationale": _text(answer.get("rationale"), 2000),
        }
        if value in NEGATIVE and isinstance(answer.get("quote"), str):
            answers[criterion["id"]]["quote"] = answer["quote"]  # checked and taken out by runs.without_unshown
    return list(answers.values()), dropped


def skipped_note(output: Row, most: int = 5) -> str:
    """What a run's timeline entry says about pages that could not be read, and about those that the browser could not
    open and that were read without their scripts. Empty when there were none."""
    said = ""
    for key, what in (("skipped_pages", "could not be read"), ("browser_notes", "read without running the scripts")):
        found: Any = output.get(key)
        skipped = [str(item)[:300] for item in cast(list[Any], found)] if isinstance(found, list) else []
        if not skipped:
            continue
        more = f"; and {len(skipped) - most} more" if len(skipped) > most else ""
        pages = "1 page" if len(skipped) == 1 else f"{len(skipped)} pages"
        said += f"; {pages} {what}: {'; '.join(skipped[:most])}{more}"
    return said


def token_counts(output: Row) -> tuple[int | None, int | None]:
    return _count(output.get("input_tokens")), _count(output.get("output_tokens"))


# ---- The material a scoring model reads ----------------------------------------------------------
# The same input gives the same material, so every model that scores it reads identical text.

COMPANY_FACTS = ("name", "website", "industry", "naics_code", "employee_count", "city", "region", "country", "summary")


def one_line(value: object) -> str:
    """A value on one line, so that text from outside cannot start a line of its own in the material:
    a line there is read as a fact or as a heading."""
    return " ".join(str(value).split())


def material(company: Row, facts: list[Row], dossier: str | None = None) -> str:
    """What a scoring model is given: the company, then a dossier when one is the input, then facts.

    facts are rows with key and value, in the order given. With a dossier they are that research run's
    facts, accepted or not; without one they are the company's latest accepted fact for each key.
    """
    lines = ["COMPANY"]
    lines += [f"{column}: {one_line(company[column])}" for column in COMPANY_FACTS if company.get(column) is not None]
    if dossier:
        lines += ["", "DOSSIER", dossier.strip()]
    lines += ["", "FACTS"]
    lines += [f"{one_line(fact['key'])}: {one_line(fact['value'])}" for fact in facts] or ["(none)"]
    return "\n".join(lines)


# ---- Comparing runs ------------------------------------------------------------------------------


def compare(criteria: list[Row], in_effect: dict[str, Row], runs: dict[str, dict[str, Row]]) -> list[Row]:
    """Criterion by criterion: the answer in effect and each run's answer.

    in_effect maps a criterion id to the company's answer; runs maps a run id to that run's answers by
    criterion id. disagreement is true when the runs do not all give the same value, counting a run
    with no answer as different from a run with one.
    """
    rows: list[Row] = []
    for criterion in criteria:
        if not criterion.get("active", 1):
            continue
        given = {run_id: answers.get(criterion["id"]) for run_id, answers in runs.items()}
        values = {answer["value"] if answer else None for answer in given.values()}
        effect = in_effect.get(criterion["id"])
        rows.append(
            {
                "criterion_id": criterion["id"],
                "section": criterion["section"],
                "service_ids": criterion["service_ids"],
                "prompt": criterion["prompt"],
                "answer_type": criterion["answer_type"],
                "in_effect": effect["value"] if effect else None,
                "in_effect_source": effect.get("source") if effect else None,
                "runs": given,
                "disagreement": len(values) > 1,
            }
        )
    return rows
