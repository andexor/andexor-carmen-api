# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""What the API answers and accepts where that is more than one stored record, for the OpenAPI specification.

The records themselves are in models.py, which is generated from the database schema. An answer
here joins tables, adds computed fields, or is a small result. The smoke test checks every answer
it gets against these models (tools/contract_check.py), so one that disagrees with the code is found.
See specs/032-openapi-models/spec.md.
"""

from collections.abc import Callable
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field, RootModel

import models
from models import Row

T = TypeVar("T")
Endpoint = TypeVar("Endpoint", bound=Callable[..., Any])


def takes(model: type[BaseModel]) -> Callable[[Endpoint], Endpoint]:
    """Declare the body of a route for the specification. The code still reads and checks the body
    itself, so nothing the API accepts today is refused because of a model."""

    def mark(endpoint: Endpoint) -> Endpoint:
        setattr(endpoint, "body_model", model)
        return endpoint

    return mark


# ---- Lists ---------------------------------------------------------------------------------------


class Page(Row, Generic[T]):
    """One page of a list. next_cursor is passed as cursor to read the next page, and is null on the last one.
    total is how many rows the whole list holds."""

    items: list[T]
    next_cursor: str | None
    total: int


class Items(Row, Generic[T]):
    """A whole list."""

    items: list[T]


class Counted(Items[T], Generic[T]):
    """A whole list, with how many rows it holds."""

    total: int


# ---- Records with more than their row ------------------------------------------------------------


class DealOut(models.Deal):
    company_id: str = Field(description="The company of the record's property")
    company_name: str
    service_ids: list[str]
    stage_entered_at: str


class AgreementOut(models.Agreement):
    company_id: str = Field(description="The company of the record's property")
    company_name: str
    service_ids: list[str]


class AgreementDetail(AgreementOut):
    children: list[AgreementOut]
    documents: list[models.Document]


class ServiceScore(Row):
    """The scores of one service, for a company or by a run. Fit or Need is null while no question of that
    section has an answer. confidence is the weight answered over the weight of all the questions that
    count for the service, Fit and Need together. A run from before 2026-12-08 kept no Fit and no recommendation."""

    service_id: str
    name: str
    offered: int
    fit_score: int | None
    need_score: int | None
    confidence: int | None
    recommendation: str | None = Field(description="A code of the SRT domain RECOMMENDATION, from this service's own numbers")
    property_id: str | None = Field(None, description="The property whose scores these are: of the company's properties, the one with the highest Need for the service, the primary one on a tie (specs/126-properties/spec.md). Null for a run's own scores")


class LeadService(Row):
    """The service whose scores are the company's: the best of the offered services that have a score."""

    id: str
    name: str


class MatchedContact(Row):
    id: str
    name: str | None
    email: str | None
    phone: str | None


class NextTask(Row):
    id: str
    title: str
    due_date: str | None


class Report(Row):
    """A scoring run that was applied to the company. applied_at moves when a person applies the run again."""

    id: str
    created_at: str
    applied_at: str | None


class Question(models.Qna):
    """A question with its answers, the newest first. It is open while it has none."""

    company_name: str
    report: Report | None  # the report it is about; none: about the company
    previous_report: Report | None  # of a RECOMMENDATION_CHANGE: the report before it
    answers: list[models.QnaAnswer]


class CompanyOut(models.Company):
    """A company as it is answered: its row, with what is its primary property's and the combined stage of its properties
    (specs/126-properties/spec.md). Every company has a primary property, of kind NO_WEBSITE while its website is not known."""

    website: str | None = Field(description="The website of the primary property; null while it is of kind NO_WEBSITE")
    domain: str | None = Field(description="The domain of the primary property; null for a platform page and for NO_WEBSITE")
    stage: str = Field(description="The combined stage of the company's properties, a code of the SRT domain PROPERTY_STAGE: DISQUALIFIED when any property is, else the most advanced")
    disqualified_reason: str | None = Field(description="The reason of a disqualified property, the primary one first")
    logo_website: str | None = Field(description="The website the primary property's icon was last looked for at")
    logo_at: str | None = Field(description="When the primary property's icon was stored, a time in UTC, ISO 8601")
    logo_key: str | None = Field(description="The key of the primary property's stored icon")


class CompanyListItem(CompanyOut):
    next_task: NextTask | None
    next_question: Question | None  # the oldest open question
    last_activity_at: str | None
    matched_contacts: list[MatchedContact]
    reason: str | None  # one line for a Skip or a Reach out of the lead service: the question that counts most, with its answer; else none
    lead_service: LeadService | None  # none: no offered service has a score
    pending: int = Field(description="How many items of pending work the company has (GET /api/v1/companies/{id}/pending): 0 when nothing is on its way")


class FacetOption(Row):
    value: str  # what the filter is given to choose this option
    label: str | None  # the words for it: the label of a code, the name of a service, or the value itself
    count: int  # the companies it would match with every other filter and the search applied


class Facet(Row):
    items: list[FacetOption]
    total: int  # how many options there are; more than items holds when an open filter is cut


class CompanyFacets(Row):
    stage: Facet
    source: Facet
    recommendation: Facet
    geographic_scale: Facet
    need_service_id: Facet
    place: Facet
    postal_code: Facet
    pending: Facet


class CompanyCreateBody(models.CompanyBody):
    pipeline_test: bool | None = Field(
        None,
        description=(
            "A testing option, accepted in the preview only (400 elsewhere), and only when the company is created. With true, Carmen does not"
            " research and score the company by itself, so no model is paid. Default false: a company with no score is researched and scored once."
        ),
    )
    pipeline_auto_run: bool | None = Field(
        None,
        description=(
            "A testing option for the pipeline's smoke test, accepted in the preview only and only with pipeline_test. With true, the first"
            " research and scoring of the company's property (the run trigger FIRST_SCORE) are started at once with the stub model, which is"
            " free and is not held by the screening rules, and the result is applied."
        ),
    )


class CompanyEdit(models.CompanyBody):
    """The fields of a company that an edit may change, and the reason for a change of stage."""

    stage_change_reason: str | None = Field(None, description="Why the stage changes, at most 2000 characters. It is kept in the stage history, and is refused in an edit that names no stage. The column of the same name in an answer is always empty")


class StageChange(models.PropertyStageHistory):
    """One change of a property's stage, with the property's scores at that moment. from_stage is null in
    the first row of a property, which is its creation. The names are read when the list is answered."""

    from_stage: str | None = Field(description="A code of the SRT domain PROPERTY_STAGE")
    to_stage: str = Field(description="A code of the SRT domain PROPERTY_STAGE")
    source: str = Field(description="A code of the SRT domain STAGE_CHANGE_SOURCE: PERSON or AUTOMATIC")
    changed_by: str | None = Field(description="The user who changed it. Null for AUTOMATIC, and for a caller with no user")
    recommendation: str | None = Field(description="A code of the SRT domain RECOMMENDATION: the property's, when the stage changed")
    company_id: str
    website: str | None = Field(description="The property's website as it is now")
    domain: str | None = Field(description="The property's domain as it is now")
    company_name: str | None
    lead_service_name: str | None
    changed_by_name: str | None


class PropertyCreateBody(models.PropertyBody):
    """A new property of a company. website is required; its domain and kind come from it (specs/126-properties/spec.md, FR-006)."""

    stage_change_reason: str | None = Field(None, description="Why the property starts in its stage, at most 2000 characters. It is kept in the stage history")


class PropertyEdit(models.PropertyBody):
    """The fields of a property that an edit may change, and the reason for a change of stage."""

    stage_change_reason: str | None = Field(None, description="Why the stage changes, at most 2000 characters. It is kept in the stage history, and is refused in an edit that names no stage. The column of the same name in an answer is always empty")


class DisqualifyBody(BaseModel):
    """Disqualify every property of a company at once (specs/126-properties/spec.md, decision 12)."""

    reason: str = Field(description="Why the business is disqualified, 1 to 2000 characters. Each property keeps it as its disqualified_reason and in its stage history")


class OwnershipBody(BaseModel):
    """A person's decision about who holds a property (specs/126-properties/spec.md, decisions 19 and 23)."""

    ownership: str = Field(description="A code of the SRT domain PROPERTY_OWNERSHIP: CONFIRMED or UNCONFIRMED. Confirming a property ends its hold")
    reason: str | None = Field(None, description="Why, at most 2000 characters. It is kept in the ownership history")


class HoldBody(BaseModel):
    """Hold an unconfirmed property in Ownership to review with a note (decision 24)."""

    note: str = Field(description="Why it is held, 1 to 2000 characters. It is kept in the ownership history and shown in the review")


class MoveBody(BaseModel):
    """Move a property, with all of its data, to another company (decision 25)."""

    company_id: str = Field(description="The company the property moves to. The property is then CONFIRMED for it")
    reason: str | None = Field(None, description="Why, at most 2000 characters. It is kept in the ownership history")


class ReconsiderBody(BaseModel):
    """Take a host off the list of hosts that are not related to a company (decision 26)."""

    host: str = Field(description="The host as the list names it")


class ConflictResolveBody(BaseModel):
    """Keep a property with the company that holds it, and close the conflict (decision 24)."""

    note: str | None = Field(None, description="Why, at most 2000 characters")


class OwnershipChange(models.PropertyOwnershipHistory):
    """One decision about who holds a property, with the names read when the list is answered."""

    company_name: str | None = Field(description="The name of the company that held the property after the change")
    from_company_name: str | None = Field(description="For a move: the name of the company that held it before")
    changed_by_name: str | None = Field(description="The name of the person who decided. Null for AUTOMATIC")


class OwnershipReviewItem(Row):
    """One entry of Ownership to review (decision 24): a property whose ownership is UNCONFIRMED, or a site that research
    found for a company and that another company's property holds (a conflict)."""

    item: str = Field(description="UNCONFIRMED or CONFLICT")
    conflict_id: str | None = Field(description="The conflict, for item CONFLICT")
    property_id: str = Field(description="The property: the unconfirmed one, or the one another company holds")
    company_id: str = Field(description="UNCONFIRMED: the company the property is under. CONFLICT: the company research found the site for")
    company_name: str | None
    website: str | None = Field(description="The property's website; for a conflict, the site as research found it")
    domain: str | None
    kind: str | None = Field(description="A code of the SRT domain PROPERTY_KIND")
    holder_company_id: str | None = Field(description="CONFLICT: the company whose property holds the site")
    holder_company_name: str | None = Field(description="CONFLICT: its name")
    ai_run_id: str | None = Field(description="CONFLICT: the research run that found the site")
    found_at: str = Field(description="When the property was made or the conflict was found, a time in UTC, ISO 8601")
    held_at: str | None = Field(description="UNCONFIRMED: when a person held it for review, a time in UTC, ISO 8601")
    held_note: str | None = Field(description="UNCONFIRMED: the note of the latest hold")
    site_owner: dict[str, str] = Field(description="UNCONFIRMED: who runs the site, as research found it: the current facts site_owner_name, site_owner_email, site_owner_phone, and site_owner_address that it holds")


class CompanyDetail(CompanyOut):
    properties: list[models.Property] = Field(description="The company's properties, its primary property first. The company's stage is their combined stage")
    contacts: list[models.Contact]
    open_tasks: list[models.Task]
    services: list[ServiceScore]
    open_deals: list[DealOut]
    active_agreements: list[AgreementOut]


class Scores(Row):
    """A company's combined scores after the answers of one of its properties changed (specs/126-properties/spec.md)."""

    fit_score: int | None
    need_score: int | None
    confidence: int | None
    recommendation: str | None
    property_id: str | None = Field(None, description="The property the company's scores are from: the property of its lead service's scores")
    services: list[ServiceScore]
    lead_service: LeadService | None


class Criterion(models.RubricCriterion):
    service_ids: list[str] = Field(description="The services the question is about. None: a general FIT question, which is about every service")


class CriterionBody(models.CriterionBody):
    service_ids: list[str] | None = Field(None, description="The services the question is about, replacing the ones it had. A NEED question needs at least one")
    offering_ids: list[str] | None = Field(
        None, description="The offerings the question is about, replacing the ones it had. Each is an offering of a service the question is about"
    )


class RubricQuestion(Criterion):
    offering_ids: list[str] = Field(
        description="The offerings the question is about. A link to an offering of a service the question is no longer about is kept and counts for nothing"
    )


class Answer(Criterion):
    """A criterion with the property's answer to it, if it has one."""

    property_id: str | None = Field(description="The property whose answer this is. Null when the property has no answer to the question")
    value: str | None
    points: float | None
    source: str | None
    ai_run_id: str | None
    answered_by: str | None
    answered_at: str | None
    cleared_by: str | None = Field(description="The person who cleared the question, which automation then does not fill")
    cleared_at: str | None
    from_property_id: str | None = Field(
        description="The property whose answer value is. In the company's combined view, the answer to a company-wide question is the company's: the best answer of its properties that count, so it can be another property's than property_id (specs/128-online-checkout/spec.md). Null with no answer"
    )
    from_site: str | None = Field(description="The domain, else the website, of from_property_id when it is another property than property_id. Null otherwise")


class ServiceReason(Answer):
    """A question that is about a service, with the company's answer if it has one. scored says whether
    it is in the score, and an empty service_ids that it is general: about every service."""

    effect: float | None = Field(description="What the answer does to the score: for FIT its weight times the points it earned, for NEED its weight times the points it did not earn. Null with no answer, and for a question that is not in the score")


class CompanyOffering(Row):
    """One offering of a service that a company needs: its own Need and confidence. It has no Fit of its own; its service's Fit holds."""

    offering_id: str
    name: str
    description: str | None
    offered: int
    need_score: int
    confidence: int = Field(description="The weight answered over the weight of all the NEED questions about this offering, 0 to 100")
    reason: str | None = Field(description="One line: the answer that shows the need most, with its question")


class CompanyService(Row):
    """One service for one company: its own Fit, Need, confidence, and recommendation, with the reason in one line."""

    service_id: str
    name: str
    category: str | None
    offered: int = Field(description="0: the service is scored and shown, and is never the lead service")
    sort_order: int
    scored: bool = Field(description="False: no scored question that names this service has an answer yet, and every score is null")
    lead: bool = Field(description="True for the lead service, whose scores are the company's")
    fit_score: int | None
    need_score: int | None
    confidence: int | None
    recommendation: str | None = Field(description="A code of the SRT domain RECOMMENDATION, from this service's own numbers")
    property_id: str | None = Field(None, description="The property whose scores these are: of the company's properties, the one with the highest Need for the service, the primary one on a tie (specs/126-properties/spec.md). Null for a run's own scores")
    reason: str | None = Field(description="One line for a Skip or a Reach out: the question that counts most for this service, with its answer")
    offerings: list[CompanyOffering] = Field(description="The offerings of this service that have a Need, the highest Need first")
    other_offerings: int = Field(description="How many more offerings this service has, with no Need yet. GET /api/v1/services/{service_id}/offerings lists all of them")


class FactKey(Row):
    """A fact key: one from the catalog, or one that only stored facts use, which has no label."""

    key: str
    label: str | None
    value_type: str
    description: str | None
    sort_order: int | None


class ModelOut(models.AiModel):
    runnable: bool


class ModelStats(Row):
    ai_model_id: str
    label: str
    provider: str
    kind: str
    runs: int
    failures: int
    average_rating: float | None
    average_duration_ms: float | None
    average_tokens: float | None
    agreement_rate: float | None
    answers_strong: int = Field(description="Questions answered on strong evidence")
    answers_weak: int = Field(description="Questions answered on weak evidence, which are in the scores")
    answers_fact: int = Field(description="Questions that code answered from a fact")
    answers_not_rated: int = Field(description="Questions answered by a model that does not rate its evidence")
    unknown_weak: int = Field(description="Questions left out of the scores because the evidence was weak")
    unknown_not_sure: int = Field(description="Questions left out of the scores because the model was not sure")
    unknown_no_evidence: int = Field(description="Questions left out of the scores because the model answered NO and named nothing published that shows it")


# ---- AI runs -------------------------------------------------------------------------------------


class RunOut(models.AiRun):
    company_id: str = Field(description="The company of the run's property")
    model_label: str
    cost_usd: float | None = Field(
        description="What the run cost in US dollars at the model's list price. Null while it is under way, and when its tokens or the model's price are not known"
    )
    lead_service_name: str | None = Field(description="The name of the service whose scores are the run's (lead_service_id). Null for a research run, and when no offered service was scored")
    provider: str
    answers_strong: int = Field(description="Questions answered on strong evidence")
    answers_weak: int = Field(description="Questions answered on weak evidence, which are in the scores")
    answers_fact: int = Field(description="Questions that code answered from a fact")
    answers_not_rated: int = Field(description="Questions answered by a model that does not rate its evidence")
    unknown_weak: int = Field(description="Questions left out of the scores because the evidence was weak")
    unknown_not_sure: int = Field(description="Questions left out of the scores because the model was not sure")
    unknown_no_evidence: int = Field(description="Questions left out of the scores because the model answered NO and named nothing published that shows it")


class RunAnswer(Row):
    criterion_id: str
    section: str
    service_ids: list[str]
    prompt: str
    answer_type: str
    value: str | None
    points: float | None
    probability: float | None
    rationale: str | None
    basis: str | None = Field(None, description="A code of the SRT domain ANSWER_BASIS, for an answer")
    research_value: str | None = Field(None, description="What the scored research said, when a fact that a person entered answered instead and the two differ")
    kept_reason: str | None = Field(None, description="A code of the SRT domain KEPT_REASON, when applying the run kept what a person decided and the run's answer differs from it")
    kept_value: str | None = Field(None, description="What was kept in place of the run's answer")
    reason: str | None = Field(None, description="A code of the SRT domain UNKNOWN_REASON, for a question left unknown")
    leaning: str | None = None
    leaning_probability: float | None = None
    evidence: float | None = None
    evidence_needed: float | None = None
    question: str | None = None


class RunDetail(RunOut):
    """A research run carries its dossier and facts; a scoring run its answers and services."""

    dossier: str | None = None
    facts: list[models.AiRunFact] | None = None
    answers: list[RunAnswer] | None = None
    services: list[ServiceScore] | None = None


class RunIds(Row):
    run_ids: list[str]
    held_run_ids: list[str] = Field(
        default_factory=list,
        description="The runs that wait for the daily AI budget (status HELD) and start when a day has room. Always empty for a run a person starts",
    )
    resume_at: str | None = Field(None, description="When the next day of the budget begins (00:00 UTC), when a run is held; otherwise null")


class CompareAnswer(Row):
    value: str | None
    points: float | None
    probability: float | None
    rationale: str | None
    basis: str | None = Field(None, description="A code of the SRT domain ANSWER_BASIS, for an answer")
    research_value: str | None = Field(None, description="What the scored research said, when a fact that a person entered answered instead and the two differ")
    kept_reason: str | None = Field(None, description="A code of the SRT domain KEPT_REASON, when applying the run kept what a person decided and the run's answer differs from it")
    kept_value: str | None = Field(None, description="What was kept in place of the run's answer")
    reason: str | None = Field(None, description="A code of the SRT domain UNKNOWN_REASON, for a question left unknown")
    leaning: str | None = None
    leaning_probability: float | None = None
    evidence: float | None = None
    evidence_needed: float | None = None
    question: str | None = None


class CompareItem(Row):
    criterion_id: str
    section: str
    service_ids: list[str]
    prompt: str
    answer_type: str
    in_effect: str | None
    in_effect_source: str | None = Field(None, description="Who gave the answer in effect: a code of the SRT domain ANSWER_SOURCE")
    runs: dict[str, CompareAnswer | None]
    disagreement: bool


class Comparison(Row):
    runs: list[RunOut]
    items: list[CompareItem]


# ---- Service proposals ---------------------------------------------------------------------------


class ProposalAnswer(Row):
    criterion_id: str
    prompt: str
    value: str | None
    points: float | None
    source: str | None
    rationale: str | None


class ProposalFact(Row):
    key: str
    value: str | None


class Proposal(Row):
    service_id: str
    name: str
    category: str
    need_score: int | None
    confidence: int | None
    answers: list[ProposalAnswer]
    facts: list[ProposalFact]


class Proposals(Row):
    property_id: str | None = Field(description="The property whose scores these are (specs/126-properties/spec.md)")
    scored_at: str | None = Field(description="When the property was scored")
    items: list[Proposal]


class Queued(Row):
    queued: bool


class Budget(Row):
    """Today's AI budget (specs/123-daily-ai-budget/spec.md). A day begins at 00:00 UTC."""

    date: str = Field(description="Today, in UTC")
    budget_usd: float = Field(description="The setting ai.daily_budget_usd")
    spent_usd: float = Field(description="What the runs that began today cost, with an estimate for a run whose cost is not known yet")
    reached: bool = Field(description="True when what was spent is at the budget or past it: only a run a person starts runs then")
    held_runs: int = Field(description="The runs that wait for a day with room (status HELD)")
    waiting_proposals: int = Field(description="The proposals jobs that wait for their next try, for room in the budget or after a failure")
    resume_at: str = Field(description="When the next day of the budget begins")


# ---- Reports on the models -----------------------------------------------------------------------


class ModelFindingBase(Row):
    """What one model made of one question. No company, run, or free text of a run is in it."""

    ai_model_id: str
    model_label: str
    provider: str
    criterion_id: str
    section: str
    question: str
    finding: str = Field(description="STRONG, WEAK, NOT_SURE, NOT_RATED (the model rates no evidence), or NO_EVIDENCE (a NO with nothing published that shows it)")
    counted: bool = Field(description="True when the answer is in the scores of its run, false when the question was left unknown")
    answer: str | None = Field(description="The answer, or the answer the model leaned to. Null when it leaned to none, and for every number question")


class ModelReportCount(ModelFindingBase):
    findings: int = Field(description="How many times, over all runs")
    companies: int = Field(description="For how many different companies")


class ModelFinding(ModelFindingBase):
    """One finding of one run, without its company."""

    question_asked: str | None = Field(description="The question as the model was asked it")
    probability: float | None = Field(description="The model's probability, when it gives one. For NOT_SURE: the probability of yes")
    evidence: float | None = Field(description="The score of whether there was enough information")
    evidence_needed: float | None = Field(description="The score that was needed when the run was made")
    explanation: str | None = Field(description="The rationale or note of the run, with what is known to point to the company replaced by [removed]")
    run_date: str = Field(description="The day the run was made (UTC), as YYYY-MM-DD")
    run_rating: int | None = Field(description="The rating a person gave the run, 1 to 5")


# ---- Uptime, Today, imports, and small results ---------------------------------------------------


class Uptime(Row):
    percent: float | None
    checks: int
    up: int
    window_days: int
    measuring: bool
    items: list[models.UptimeCheck]


class PendingItem(Row):
    """Work that Carmen has started or will start by itself, whose data has not arrived yet (specs/127-pending-data/spec.md)."""

    kind: str = Field(description="A code of the SRT domain PENDING_KIND: RESEARCH_RUN, SCORING_RUN, FIRST_SCORE, FOUND_SITES, LOGO, UPTIME, or PROPOSALS")
    property_id: str = Field(description="The property the work is about")
    website: str | None = Field(description="The property's website, as stored")
    reason: str = Field(
        description="A code of the SRT domain PENDING_REASON: why it waits. QUEUED, RUNNING, AFTER_RESEARCH, DAILY_BUDGET, DAILY_CAP, SWITCH_OFF, NO_MODEL, NEXT_SCHEDULER_RUN, or NEXT_CHECK"
    )
    at: str | None = Field(description="A time in UTC, ISO 8601: the earliest time the work starts or is done, when the reason has one; else null")
    fills: list[str] = Field(description="Codes of the SRT domain PENDING_FIELD: the fields whose data the work brings, where a screen shows Pending")
    run_id: str | None = Field(description="The run, for a run and for the check of the sites a research run found; else null")
    agreement_id: str | None = Field(description="The agreement, for service proposals; else null")
    checks: int | None = Field(description="For uptime: the checks the property has so far; else null")
    window_days: int | None = Field(description="For uptime: the checks it gets in all, the setting uptime.window_days; else null")


class PendingList(Counted[PendingItem]):
    pass


class TaskOfCompany(models.Task):
    company_name: str | None


class DealOfCompany(models.Deal):
    company_id: str = Field(description="The company of the record's property")
    company_name: str


class AgreementRenewing(models.Agreement):
    company_id: str = Field(description="The company of the record's property")
    company_name: str
    notice_date: str


class RunInProgress(Row):
    id: str
    company_id: str
    property_id: str
    company_name: str
    kind: str
    ai_model_id: str
    status: str
    created_at: str
    started_at: str | None


class NeedService(Row):
    service_id: str
    name: str
    need_score: int | None  # none: the lead service is scored by its Fit alone


class TodayLead(CompanyOut):
    need_service: NeedService | None


class TodayTotals(Row):
    """How many rows each list of Today holds in all."""

    tasks_overdue: int
    tasks_due: int
    leads_unscored: int
    top_leads: int
    deals_without_task: int
    agreements_renewing: int
    runs_in_progress: int


class Today(Row):
    totals: TodayTotals
    date: str
    time_zone: str
    tasks_overdue: list[TaskOfCompany]
    tasks_due: list[TaskOfCompany]
    leads_unscored: list[CompanyOut]
    top_leads: list[TodayLead]
    deals_without_task: list[DealOfCompany]
    agreements_renewing: list[AgreementRenewing]
    runs_in_progress: list[RunInProgress]


class ImportDuplicate(Row):
    """A row that repeats a website: of an earlier row of the file, or of a company already stored."""

    row: int
    domain: str
    of_row: int | None = None
    company_id: str | None = None


class ImportError(Row):
    row: int
    error: str


class ImportStatus(models.ImportBatch):
    status: str
    message: str | None
    duplicates: list[ImportDuplicate]
    errors: list[ImportError]


class ImportPreview(Row):
    headers: list[str]
    mapping: dict[str, str | None]
    targets: list[str]
    row_count: int
    rows: list[list[str]]


class ImportUndone(Row):
    deleted: int
    kept: int


class Created(Row):
    id: str


class LeadResult(Row):
    company_id: str
    created: bool


class FactsAdded(Row):
    added: int


class Recomputed(Row):
    companies: int


class Logo(Row):
    logo_at: str | None  # when the stored icon was stored; none when the website has no icon that can be used


class SchedulerRun(Row):
    completed: int
    expired: int
    uptime: int
    logos: int  # companies whose website was looked at for an icon, with or without one found
    rescored: int  # 1 when the rescore job was put on the queue, else 0: the scheduler itself rescores nothing
    runs_stopped: int
    runs_released: int  # runs that waited for the daily AI budget and that this run put back on the queue
    imports_stopped: int
    alerts: int
    applied: int  # scoring results that a cut-off delivery had left unapplied, and this run applied
    proposals: int  # proposals jobs that a completed agreement made due and that this run put on the queue
    auto_runs: int  # properties with no score whose research and scoring this run started by itself (FIRST_SCORE)
    found_sites: int  # research runs whose found sites were not checked after a while, and that this run put on the queue
    digest: str | None
    failed: list[str]


# ---- Bodies that are not one record's fields -----------------------------------------------------
# The fields of a record's body are in models.py, generated from the field lists in records.py.


class FactIn(BaseModel):
    key: str | None = None
    value: str | int | float | bool | None = None
    source_detail: str | None = None
    notes: str | None = None
    observed_at: str | None = None


PROPERTY_BODY = "The property of the company that this is about. Default: the company's primary property, which every company has"


class FactsBody(FactIn):
    """One fact, or several under facts, of one property."""

    facts: list[FactIn] | None = None
    property_id: str | None = Field(None, description=PROPERTY_BODY)


class AnswerIn(BaseModel):
    criterion_id: str = Field(description="The rubric question")
    value: str | int | float | None = Field(
        None, description="The answer, which is then yours: no run replaces it. Null or empty removes an existing answer and keeps the question empty; for a question with no answer it does nothing"
    )
    clear: bool | None = Field(None, description="True keeps an unanswered question empty, so that no run fills it. Default false. Not with a value or automatic")
    automatic: bool | None = Field(
        None,
        description="True hands the question back to automation: what you set or cleared is removed, and the answer of the newest applied run takes its place. Default false. Not with a value or clear. It pays nothing",
    )


class FactKeyBody(BaseModel):
    key: str = Field(description="The fact key to hand back to automation")
    property_id: str | None = Field(None, description=PROPERTY_BODY)


class AnswersBody(BaseModel):
    answers: list[AnswerIn]
    property_id: str | None = Field(None, description=PROPERTY_BODY)


class DealBody(models.DealBody):
    service_ids: list[str] | None = None


class AgreementBody(models.AgreementBody):
    service_ids: list[str] | None = None


class AgreementCreateBody(AgreementBody):
    pipeline_test: bool | None = Field(
        None,
        description=(
            "A testing option for the pipeline's smoke test, accepted in the preview only (400 elsewhere), and only when the agreement is created."
            " With true, the agreement's proposals job uses the stub model, and its proposals email and renewal alert are stubbed: no model is"
            " paid and no email is sent. Default false: real models and real email."
        ),
    )


class RenewalBody(BaseModel):
    """An approval of one more term. It names the end date it is for, so that it is given only once."""

    end_date: str = Field(description="The agreement's end date as the caller saw it. A date, ISO 8601")


APPLY_OPTION = (
    "Default true: with one model of each part, the research facts are accepted and the scores applied to the company with no approval. With false, nothing is"
    " changed on the company: use it to try a model. Several models are always a comparison, which changes nothing. It does not change the cost"
)


RUN_PROPERTY = "The property to research or score, one of the company's. Without it, the company's primary property. A property with no website has no run yet (409)"


class StartRunsBody(BaseModel):
    kind: str | None = Field(None, description="RESEARCH or SCORING. Each research run is scored by itself")
    ai_model_ids: list[str] | None = Field(
        None, description="The models. Real models cost money. The stub costs nothing, and its research is scored by the stub alone: a real model may not score it"
    )
    input_run_id: str | None = Field(None, description="For SCORING: the research run of the same property to score. Without it, the property's current facts are scored")
    apply: bool | None = Field(None, description=APPLY_OPTION)
    property_id: str | None = Field(None, description=RUN_PROPERTY)


class ResearchAndScoreBody(BaseModel):
    research_model_id: str | None = Field(None, description="The research model. A real model costs money. The stub costs nothing and is never mixed with a real model")
    scoring_model_ids: list[str] | None = Field(None, description="The scoring models. One is applied; several are a comparison, which changes nothing")
    apply: bool | None = Field(None, description=APPLY_OPTION)
    property_id: str | None = Field(None, description=RUN_PROPERTY)


class Decision(BaseModel):
    id: str
    decision: str


class DecideBody(BaseModel):
    """One decision for every fact of the run (all), or one for each fact named (decisions)."""

    all: str | None = None
    decisions: list[Decision] | None = None


class CsvBody(BaseModel):
    csv: str


class ImportBody(CsvBody):
    file_name: str | None = None
    mapping: dict[str, str | None] | None = None
    pipeline_test: bool | None = Field(
        None,
        description="A testing option, accepted in the preview only (400 elsewhere). With true, Carmen does not research and score the companies of this import by itself, so no model is paid.",
    )


class LeadContact(BaseModel):
    name: str | None = None
    email: str | None = None


class LeadBody(BaseModel):
    source: str
    source_ref: str | None = None
    name: str | None = None
    website: str | None = None
    note: str | None = None
    contact: LeadContact | None = None
    facts: list[FactIn] | None = None
    pipeline_test: bool | None = Field(
        None,
        description="A testing option, accepted in the preview only (refused elsewhere). With true, Carmen does not research and score a company that this lead makes, so no model is paid.",
    )


class MachineFactsBody(BaseModel):
    domain: str | None = None
    company_id: str | None = None
    source: str
    facts: list[FactIn]


class PreferenceBody(RootModel[dict[str, Any]]):
    """Settings of one view with their new values. A null value removes the setting."""


class Preference(Row):
    view: str
    settings: dict[str, Any]
    updated_at: str


class SettingsBody(RootModel[dict[str, str | int]]):
    """Setting keys with their new values."""
