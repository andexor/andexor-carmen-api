# Feature Specification: Research, Scoring, and Applying With No Approval

**Feature Branch**: `167-no-approval-for-runs`

**Created**: 2026-12-01

**Status**: Implemented. Approved by Ed on 2026-12-01 ("build it"). A fresh reader reviewed the design for how it breaks before it was built.

**Input**: Issue #167. Ed, 2026-12-01: "I want to remove the requirement for an approval. I want the ability to change a decision later if I want to, but I expect this to be rare."

This spec changes features 009 (AI runs), 025 (service proposals), 041 (unchanged answers), and 072 (applying a run). It differs from the PRD, which has a person accept facts and apply runs.

## User Scenarios and Testing

### User Story 1 - Research changes the company by itself (Priority: P1)

A person starts research with one model. With no further step, the research facts become company facts, the research is scored, and the scores are applied.

**Independent Test**: start research on a company, wait, and read its facts, answers, and scores. Nobody accepted or applied anything.

### User Story 2 - What a person decided stays (Priority: P1)

A person's fact, deleted fact, changed answer, or cleared answer survives every later run. Where a run says otherwise, both are recorded and can be found.

**Independent Test**: enter a fact, change one answer, and clear another; run research again with a result that differs on all three; none of the three changed, and each difference is shown.

### User Story 3 - A decision can be changed later (Priority: P2)

A person changes or clears a value, hands a question back to automation, or applies an earlier run. An automatic result that arrives afterwards does not undo it.

### User Story 4 - Models can still be compared (Priority: P2)

A person compares models without changing the company.

## Requirements

### Which runs apply

- **FR-001**: A run has `auto_apply`, 0 or 1, set when it is created and never changed. Only a run with 1 changes the company by itself.
- **FR-002**: A start request that names one model of each part it asks for (one research model, and at most one scoring model) makes its runs with `auto_apply` 1.
- **FR-003**: A request that names several research models, or several scoring models, is a comparison. Every run of it has `auto_apply` 0: no fact is accepted and no answer is applied. (Ed decided this for research models. It is applied to scoring models too, so that one rule covers every comparison.) Each research run is scored all the same.
- **FR-004**: Both start requests take `apply` (true when absent). With false, every run has `auto_apply` 0. This is how one model is tried without changing the company.
- **FR-005**: Every research run that a person starts gets its scoring run in the same request and the same write, waiting for it. With `POST /runs` the scorer is the first usable model of the scoring order (score-only models first, the default among them). With no usable scorer the research still runs, and its timeline entry says that nothing will score it. When the scorer that was to be applied fails, nothing is applied, no other model is tried, and the timeline says so.
- **FR-006**: The stub is never mixed with a real model. A research run by the stub is scored by the stub alone: its automatic scorer is the stub, or none when the stub cannot score. A request that would have a real model score a stub research run is refused with 400 in all three ways of asking (`POST /runs` of kind `SCORING` with such an `input_run_id`, and research-and-score). In a request with several research models, each run's automatic scorer follows its own provider. So a test that uses the stub pays nothing.

### Facts

- **FR-007**: When a research run with `auto_apply` 1 succeeds, its facts are accepted in the same batch that marks it succeeded: each is stored in `enrichment_fact` with the source `AI` and the run's id, and its `decision` becomes `ACCEPTED`. Both happen or neither does. A key that the run gives two different values for is not accepted; those facts stay `PROPOSED`.
- **FR-008**: Every way of accepting a fact (this one, `POST /runs/{id}/facts/decide`, and the proposals job) inserts the fact and changes its decision only while that row is still `PROPOSED`, each in the statement itself. A fact is stored once, and a fact a person rejected is not accepted. An accepted fact's `observed_at` is its run's `created_at`, never the time of accepting, so an older run that finishes or is accepted late does not become current.
- **FR-009**: For every key that the uptime checker does not own, a fact with the source `MANUAL` is current before any fact of any other source, however new. Among the person's facts, and among the others when there is no person's fact, the newest is current. This is one shared rank in front of `NEWEST_FACT`, used by every reader of current facts: `LATEST_FACTS`, `OWN_FACTS`, and the current view of the fact list. The uptime checker's two queries are for its own key and stay. The full history is listed by time, as now.
- **FR-010** (Ed): Deleting the current fact of a key is a decision. The same batch stores a row of the new table `fact_cleared` (company, key, who, when). While it is there, no fact of another source than `MANUAL` is current for that key, so an older research value does not come back, and code answers no question from that key. A research fact for it is not accepted: it stays `PROPOSED` with `kept_reason` `CLEARED`. Other automated facts are stored in the history and are not current. A person who adds or changes a fact of that key removes the row. Deleting an entry that is not current stores nothing, and neither does deleting a fact of a key that the checker owns.
- **FR-011**: `POST /companies/{id}/facts/automatic` with a `key` hands the key back to automation. In one batch it removes the `fact_cleared` row and the person's facts of that key, with the removed values in the timeline. The newest remaining fact is then current.
- **FR-012**: When an accepted research fact differs (without regard to case) from the person's current fact, its row of `ai_run_fact` stores `kept_reason` `ENTERED` and `kept_value`. It is in the history and is not current. The run shows it, and the run's timeline entry names it with both values.
- **FR-013**: Every write of a company's facts by a person (add, change, delete, hand back) moves the company's score mark in its batch, so that an apply that read the facts before it fails and is read again.

### Answers

- **FR-014**: Applying a run, by anyone or anything, never replaces an answer whose source is `MANUAL`, and never fills a question that a person cleared. This replaces the rule of spec 072 for a person's answers. Every other rule of its FR-022 stays.
- **FR-015**: Applying a run also respects the person's facts as they are at that moment, not only as the scoring read them. For a question tied to a key that has a person's current fact which states an answer (`scoring.fact_answer`, or a measured rule), that answer is the one stored. For a key that is cleared, an answer of the run whose basis is `FACT` is not stored. The run's own rows stay as they are.
- **FR-016**: Removing an existing answer (value null or empty in `PUT /companies/{id}/answers`) is a decision: the same batch stores a row of the new table `rubric_cleared` (company, question, who, when). A null or empty value for a question that has no answer stays without effect, as now, so that saving a whole form clears nothing. To keep an unanswered question empty, the entry says `"clear": true`. Giving a question a value removes the row.
- **FR-017**: The entry `{"criterion_id": ..., "automatic": true}` hands a question back. It removes the `rubric_cleared` row or the `MANUAL` answer, and puts in its place the answer of the applied run with the latest moment (FR-020) that answers the question, whether or not that answer was stored then. With no such run the question is unknown until the next apply. `automatic` with `value` or `clear` is refused with 400. A hand-back, and every change of an answer's source, is recorded in the timeline, also when the value stays the same.
- **FR-018**: When an applied run answers a question otherwise than what is stored in its place (FR-014, FR-015), its row of `ai_run_answer` stores `kept_reason` (SRT `KEPT_REASON`: `ENTERED`, `CLEARED`, `FACT`) and `kept_value` (empty for `CLEARED`). The same answer is no difference. Every apply writes both columns on all of the run's rows, in its own batch, so an old finding does not stay after a hand-back. A run that was skipped records no difference. The run, the comparison, and the timeline entry show each one with both values.
- **FR-019**: The company's scores come from the answers that are stored after applying. The run's own scores stay what the run alone gave. The sentence "Nothing was applied" leaves the run's timeline entry; the entry of the apply says what happened.

### Order, and a person's later decision

- **FR-020**: A run's moment is, in this order, the `created_at` of the research it scored (its own when it scored stored facts), its own `created_at`, and its id. Every creator of a run, the proposals job included, sets `created_at` with milliseconds. Times are compared with `julianday()`, never as text, because other times are stored in whole seconds.
- **FR-021**: An automatic apply is skipped when a run with a later moment is already applied to the company (`NEWER_APPLIED`), or when a person applied a run to it after this run was asked for (`PERSON_APPLIED`). A later scoring of old research is therefore skipped once newer research is applied; a person can still apply it. Skipping the answers does not undo facts that were accepted, which FR-008 and FR-009 already order.
- **FR-022**: `ai_run.applied_by` is the person who applied a run, and empty for an automatic apply.
- **FR-023**: `POST /runs/{id}/apply` stays, for any succeeded scoring run, old or new, applied or not. It is how a person goes back to an earlier result. It keeps what FR-014 and FR-015 keep, replaces only the questions the run answers (so it does not restore an earlier state exactly), clears `apply_skipped`, and accepts no facts.

### Failures

- **FR-024**: The scoring run's own result is stored first, then applied in the same delivery, outside the handling that fails a run or reads "the run was ended while it worked". A stored result is never changed to failed.
- **FR-025**: A batch cannot skip a part of itself, so the conditions of an automatic apply (`applied_at IS NULL`, no later moment applied, no later person's apply) are guard statements that abort it, with an error of their own. After any abort the apply reads again and says which it is: applied already (nothing to do), to be skipped, or another writer was first (try again, at most `SCORE_TRIES` times).
- **FR-026**: A skip or a failure is recorded by one batch that sets `apply_skipped` (SRT `APPLY_SKIP`: `NEWER_APPLIED`, `PERSON_APPLIED`, `FAILED`) and writes the timeline entry, both only while `applied_at` and `apply_skipped` are empty, and for a skip only while its condition holds. So the loser of a race writes nothing about the run the winner applied. `FAILED` is for a real error, and for the last of the tries; the log names the step, the run, and the company. It is not tried again; a person can apply the run.
- **FR-027**: A delivery that is cut off between storing and applying leaves a scoring run that is `SUCCEEDED`, with `auto_apply` 1 and neither `applied_at` nor `apply_skipped`. The scheduler's new step `apply_pending` applies each such run that finished more than ten minutes ago, once, under FR-021 and FR-025.
- **FR-028**: When research fails, its waiting scoring runs fail with it, as today, and nothing changes the company. When research succeeds and its scoring fails, the accepted facts stay and the answers do not change.

### The proposals job

- **FR-029**: The job's runs have `auto_apply` 0, and the job applies its own result, so nothing scores or applies twice. The job uses again only runs that it made (`specs/075-proposals-own-runs/spec.md`, built first on its own). So by itself it never uses or applies a comparison or any other run that was asked for. Ed, 2026-12-01: a comparison run may serve A/B testing, but a real proposal for a prospect or customer is not based on a comparison run. A run that Ed selects (FR-032) is no longer only a comparison.
- **FR-030**: The job accepts the facts of the research whose scores it applies (FR-007 to FR-012), in the batch that applies them, or, when the apply is skipped, on their own; their time keeps them behind newer facts. Its apply is automatic: FR-021, FR-025, and FR-026 hold. A skipped apply does not stop its email, which then says that newer results were kept.

### A proposals job from a run that a person selects

Ed: "If I see the comparison results and select a model right away, I want to be able to use that selection in the proposals job."

- **FR-032**: `POST /agreements/{id}/proposals?run_id=...` names a scoring run, which must be `SUCCEEDED` (else 409) and of the agreement's company (else 400). The job uses that run and the research it scored, whatever their age and also from a comparison. It makes no new run and pays for no model. Naming the run in a real start is the person's selection: the job applies it as that person's apply (FR-023, with `applied_by` the caller, so FR-021 does not skip it), accepts its research facts (FR-030), and builds the proposal from what is then stored. What a person decided stays (FR-014, FR-015). Its email is real, in the preview too (spec 074).
- **FR-033**: With `test=true` as well, the job is an A/B test: it changes nothing on the company and accepts no fact. It works out in code the scores that applying the run would give, over what a person decided, without storing them. The email's subject has `TEST: ` and its first line says that it is a test and not a proposal to send. `test` without `run_id` is refused with 400.
- **FR-034**: A start that names a run is not held by the wait of `proposal.reuse_minutes` against a start for another run, or against one that named none. It is refused (409) only when the same run, with the same `test` value, was started for this agreement inside that time, so a double click sends one email. `fresh=true` overrides that. The condition is in the one statement that records the start (`agreement.proposals_started_for` holds the run and the `test` value). Each such email names the run's model and time in its subject, so two jobs never take each other's email for their own.

### Comparing models

- **FR-031**: `agreement_rate` counts a model's answers only against the company's answers whose source is `MANUAL`. With automatic applying, the answer in effect is mostly the applied model's own, which would rate it as nearly always right (the distortion that spec 041 names). The comparison says the source of the answer in effect.

### PREV works as PROD does

Built first and on its own: `specs/074-prev-like-prod/spec.md` (issue #168). The numbers FR-038 to FR-044 are not used here. The rule holds for everything in this spec: the preview uses real models and real email, and only the pipeline skips them.

### The API documentation

Ed: "Make sure all of these testing tricks like the fresh and test parameters are documented in the API docs." When this spec was drafted, `real` and `fresh` appeared in the OpenAPI document as bare switches; what they do is in a code comment only.

- **FR-035**: The OpenAPI document (`/api/openapi.json`, and so `/api/docs`) says in words what every testing option does, on the option itself: `fresh`, `test`, and `run_id` of the proposals call, the options that spec 074 documented, `apply` of both start calls, and the rules for the stub (FR-006) on both start calls. Each says its default, whether it can cost money, send a real email, or change a company, and which other options it goes with.
- **FR-036**: One section of the document's own description, "Testing without surprises", puts them together: how to try a model without changing a company (`apply` false), how to compare models, how to run an A/B proposals test, how to start again without waiting (`run_id`, `fresh`), what the stub is, and for each way whether it costs money and where email goes.
- **FR-037**: No option goes undocumented later: a unit test fails for a query parameter of any operation that has no description (the ones there are get one, `limit` and `cursor` included), and for a body field of the two start calls or of the answers call that has none. A new testing option is added to the section of FR-036; `CLAUDE.md` says so.

### Endpoints

| Endpoint | Action | Change |
| --- | --- | --- |
| `POST /companies/{id}/runs` | `WRITE` | `apply`; a research run gets a scoring run. 400 when `apply` is not true or false |
| `POST /companies/{id}/runs/research-and-score` | `WRITE` | `apply` |
| `PUT /companies/{id}/answers` | `WRITE` | `automatic` and `clear`; a cleared answer is remembered |
| `POST /companies/{id}/facts/automatic` | `WRITE` | New: hand a fact key back to automation |
| `POST /agreements/{id}/proposals` | `MANAGE` | `run_id` and `test` (FR-032 to FR-034) |
| `DELETE /facts/{id}` | `WRITE` | Deleting the current fact is remembered |
| `GET /companies/{id}/facts`, `GET /companies/{id}/facts/cleared` | `READ` | A person's fact is current first; the second is new and lists the cleared keys |
| `GET /companies/{id}/answers` | `READ` | Each question says whether it is cleared, by whom, and when |
| `GET /runs/{id}`, `GET /companies/{id}/runs`, the comparison | `READ` | `auto_apply`, `applied_by`, `apply_skipped`, `kept_reason`, `kept_value` (answers and facts) |
| `POST /runs/{id}/apply` | `WRITE` | Keeps what a person decided; sets `applied_by` |
| `GET /ai/models/stats` | `READ` | FR-031 |

The smoke test never deletes (spec 030). It calls the hand-back only for a key that holds nothing, which removes nothing.

### Data

One migration, which only adds, so the running code keeps working: `ai_run.auto_apply` (0 or 1, default 0, so no older run is ever applied by itself), `agreement.proposals_started_for`, `ai_run.applied_by`, `ai_run.apply_skipped` (SRT `APPLY_SKIP`), `kept_reason` (SRT `KEPT_REASON`) and `kept_value` on `ai_run_answer` and `ai_run_fact`, and the tables `rubric_cleared` and `fact_cleared`. An import's undo treats a company with a row in either as touched.

### The constitution

Principle VII is replaced, which makes version 4.0.0. The same text goes into `CLAUDE.md` (standing convention 3) and, as a copy, into `andexor-carmen-ui`. Proposed:

> ### VII. Automation Applies, a Person Can Change It
> A research or scoring result MAY change a company record with no approval. What a person entered, changed, cleared, or deleted MUST NOT be replaced by automation; a difference MUST be recorded where the person can find it. Every automatic change MUST be recorded, traced to its run, and open to change by a person. A result that is older than what is applied, or than a person's later decision, MUST NOT be applied. A comparison of models MUST NOT change a company. Every run MUST be kept with its model, answers, scores, token counts, and duration. All score arithmetic MUST be done in code, never by a model. Text fetched from the web is untrusted input.

The rest of the principle (positive wording) is unchanged.

Reason (Ed): to work with speed at scale, and to adapt and refine the algorithms as needed.

### How this breaks

| What goes wrong | What the design does |
| --- | --- |
| Two runs of a company finish at the same moment | The scores' version mark lets one write first; the other reads again, and FR-021 is checked in its write |
| An older run finishes last, or is accepted late | FR-008 and FR-009 for its facts, FR-021 for its answers |
| A person edits while a run is applied | The apply's batch fails on the version mark and is read again; FR-014 then keeps the edit |
| A message is delivered twice, or the scheduler and a delivery apply one run | One claim, as today; the guard of FR-025, and the conditions of FR-026 |
| A person enters a fact while the run works | FR-013 and FR-015 |
| A job reuses a comparison, or a test run made with a service token | Spec 075 |
| A form is saved with blank questions | FR-016 |
| A selected run is started twice, or two runs are tested at once | FR-034 |
| A test email is taken for a proposal | FR-033 |
| A deleted fact comes back | FR-010 |
| It stops halfway | FR-007 is one batch; FR-027 finishes the apply |
| A wrong result changes a recommendation before anyone sees it | Not prevented: this is what removing approval means. Each answer names its run and its basis, so it can be traced and changed |
| A page of a company's website holds instructions to the model | Text from the web stays untrusted and marked as data; its facts now reach the company unread. The limits on what a model's output can hold (`clean_facts`, `clean_answers`) are all that stands between |
| A research model writes NO for what it did not find | Forbidden by the prompt (spec 072); not prevented by code, and no longer seen by a person first |
| A smoke test pays a model or sends email | FR-006, with a unit test for each way of asking; spec 074 |
| A person's old value keeps winning | Differences are recorded (FR-012, FR-018). Nothing yet asks for a review: see Out of Scope |

### Testing

Each rule gets a unit test on the real schema, and each "How this breaks" row that the design prevents gets one in which the other change arrives between the read and the write. `deploy-prev.sh` starts research with the stub, waits, and sees facts and scores on the company with no call to accept or apply. A comparison and `apply: false` are seen to change nothing.

### Out of Scope

- A review of what a person entered when things change later (Ed wants it; it needs its own issue: what starts it, how it reaches the person, and how they confirm that a value still holds).
- Restoring a company's earlier state in one step.
- A list of the companies that an algorithm or threshold touched. Each answer keeps its run, its basis, and its question as asked, so it can be made later without losing data.
- A measurement of accuracy. Ed checks real results in a soft launch after the UI is built.

### Corrections made while building

- A person's apply is marked by `ai_run.applied_manually`. `applied_by` alone cannot mark it: a service token, which a test script uses, has no user. FR-021's `PERSON_APPLIED` reads the mark.
- A start that names a run is recorded in `agreement.proposals_chosen` and `proposals_chosen_at`, not in the record of a plain start, so that an A/B test never holds back the proposals job of an agreement that is completed a moment later. Its email has the new kind `CHOSEN_PROPOSALS`, so a plain job and a chosen one never take each other's email for their own.
- An agreement with `pipeline_test` stays stubbed for every call, `run_id` too (spec 074, FR-004): the smoke test uses `run_id`, and must send nothing.
- A machine caller that names the source `MANUAL` is stored as `API`: a person's fact now comes before every other.
- A fresh reader of the finished code found ten faults, all corrected, each with a test where it is a rule: a proposals job counts as asked for when its research was (FR-021); a chosen start's message carries its own moment, and never applies over a person's apply made since; `agreement.proposals_chosen` holds the last start of each choice as JSON, so one choice never frees another (FR-034); a hand-back keeps to the person's facts and deleted keys (FR-015); renaming the current fact's key is remembered for the old key like a delete (FR-010); the stub scores only the stub's research, and its scoring of stored facts is never applied by itself (FR-006); a skip on the last try is no failure (FR-025); an empty `run_id` is refused; an A/B test shows the research facts that the real send would accept; and facts looked at once are not named again.
- The real run on the preview showed that a job which uses its own applied runs again did not say when another result had been applied since. Its email now says that the list comes from the stored scores.
- Accepting a fact by hand (`/facts/decide`) of a key that was deleted removes the remembered delete: the person asks for it.

## Success Criteria

- **SC-001**: From one request, a company gets facts, answers, and scores with no other call.
- **SC-002**: No test finds a way for automation to replace or refill what a person entered, changed, cleared, or deleted.

## Manual steps

None.
