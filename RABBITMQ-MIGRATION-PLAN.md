# Migration plan: Cloudflare Queues to RabbitMQ

Status: preliminary planning. Nothing here is built. All discovery and planning for issue 228 is kept in this file, on
the branch `228-consider-alternatives-to-cloudflare-queues-deliveries-take-seconds-sometimes-minutes`. The work itself
will move to a new repository later and go through Spec Kit there and here.

## 1. Issue 228, as written

**Consider alternatives to Cloudflare Queues: deliveries take seconds, sometimes minutes**

Ed, 2026-12-05: messages are expected to be delivered in about 1 second. Consider alternatives to Cloudflare Queues,
such as RabbitMQ on a virtual machine or in a Docker container.

### Measured

Preview queue `andexor-carmen-api-runs-prev`, first deliveries, 2026-11-29 to 2026-12-05, from Cloudflare queue
analytics (`lagTime`, time from write to read). Production had no deliveries in that time.

| Measure | Value |
| --- | --- |
| Deliveries | 2385 |
| Median | 5.3 s |
| 90th percentile | 11 s |
| 99th percentile | 45 s |
| Longest | 363 s |
| Over 1 s | 2305 (97%) |
| Over 10 s | 321 (13%) |
| Over 60 s | 18 (0.8%) |

The consumer takes one message at a time, so some of the time can be waiting behind other work of a test run. The
158 s delivery of 2026-12-05 had no other queue job running.

### Options

| Option | What it means | Open questions |
| --- | --- | --- |
| Keep Queues | Nothing to build. Consumer concurrency can be set; the batch wait and delivery delay are already 0 | Misses the 1 s target today |
| Durable Object alarm as the job runner | Stays on Cloudflare, no server to run. At-least-once, retried on an uncaught error up to 6 times | Delay and run limits for our jobs are not measured |
| RabbitMQ on a virtual machine | We control delivery | A Worker cannot stay connected as a consumer, so a consumer or relay must run on the machine and call the API; the machine needs patching, TLS, backups, monitoring, and a second one to avoid a single point of failure; it changes the stack, so the constitution and the PRD change |

### Proposed next step

Measure first: a trial on the preview that sends the same job through Queues and through a Durable Object alarm, and
records the delay of each. Take RabbitMQ further if neither meets 1 s.

## 2. Decisions so far

All by Ed, 2026-12-05.

| # | Decision |
| --- | --- |
| 1 | Plan a migration to one standalone RabbitMQ node on a virtual machine (VM). This replaces the issue's "measure first" step |
| 2 | Producers and consumers stay Python, with `pika` |
| 3 | The new code goes into a new repository later. For now, planning only |
| 4 | RabbitMQ may run as a Docker container if that is needed |
| 5 | **No generic pipes.** Every kind of command and every kind of event has its own message class, its own exchange, its own queue, its own dead letter queue, its own producer service, and its own consumer service. Nothing is named "jobs", and no two kinds share a program |
| 6 | **Every kind works independently**, so that it can be scaled and debugged alone, and so that a fault in one, such as a badly formed message, stops nothing else |
| 7 | **Two services per kind, next to the broker**: a producer service that takes a REST call from `andexor-carmen-api` and publishes to RabbitMQ on localhost, and one or more consumer instances that take messages from RabbitMQ on localhost and call the REST API of `andexor-carmen-api` |
| 8 | **Anything that takes more than 2 seconds runs asynchronously.** No caller, a person or a service, waits on real work. No long-held request, so no test of one |
| 9 | Messages are JSON, pretty-printed, to help debugging |
| 10 | Design knowing that anything can break at any time. Error handlers are written liberally |
| 11 | One app should not be both the producer and the consumer of the same message with only a broker between its two sides. Consider dividing `andexor-carmen-api` into smaller pieces |
| 12 | Host it on Cloudflare: Cloudflare Containers instead of a VM. A move to AWS or GCP can come later; do not start there |
| 13 | **Only the messaging moves.** The real work stays in the Worker, where it is now. The problem to solve is slow delivery, and nothing else |
| 14 | The database is the durable record of work that is due, and a restart may empty the queues: a sweep per command sends again what is due (section 9.2) |
| 15 | No provider key goes into the container |
| 16 | The goal for the UI: a click is answered in 1 to 2 seconds, never a button that stays pressed. Slow work is handed off and the call returns |
| 17 | Planning only for now. Carmen must be fully working within days, before the Small Business Expo on 2026-12-16; the move to RabbitMQ may come after that date. No two-week measurement |

## 3. What exists today

One queue per environment, `andexor-carmen-api-runs-prod` and `andexor-carmen-api-runs-prev`, bound as `RUNS`. The
consumer settings are `max_batch_size` 1, `max_batch_timeout` 0, `max_retries` 1. One consumer, the `queue` method in
[src/worker.py](src/worker.py#L47), takes every message and tells the four kinds apart by which key the body holds.
This is the generic pipe that decision 5 ends.

### 3.1 Producers, message types, consumers

No message has a class. Every message is a dict literal built at the send site, and the consumer reads it with
`field(body, name)`. The proposed classes are those of section 6.

| # | Producer (function) | Started by | Message body | Class today | Proposed class | Consumer |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `store_and_queue` in [src/runs.py](src/runs.py#L162) | `POST /api/v1/companies/{id}/runs` and `POST /api/v1/companies/{id}/runs/research-and-score` | `{"run_id"}` | none (dict) | `ResearchCompany` or `ScoreCompany`, by the kind of the run | `process_run` in [src/runs.py](src/runs.py#L662) |
| 2 | `start_waiting` in [src/runs.py](src/runs.py#L630) | `process_run` itself, when a research run is stored and scoring runs wait for it. A consumer that is also a producer | `{"run_id"}` | none (dict) | `ScoreCompany` | `process_run` |
| 3 | `create_import` in [src/csv_import.py](src/csv_import.py#L163) | `POST /api/v1/imports` | `{"import_id"}` | none (dict) | `ImportCompanies` | `process_import` in [src/csv_import.py](src/csv_import.py#L244) |
| 4 | `queue_proposals` in [src/proposals.py](src/proposals.py#L177) | The proposals start route ([src/proposals.py](src/proposals.py#L291)); an agreement edit that completes a one-time agreement ([src/app.py](src/app.py#L2194)); the scheduler's `end_agreements` and `queue_due_proposals` ([src/scheduler.py](src/scheduler.py#L143)) | `{"proposal_agreement_id", "fresh", "at"}` plus, for a chosen run, `chosen_run_id`, `test`, `by` | none (dict) | `ProposeServices` | `process_proposals` in [src/proposals.py](src/proposals.py#L512). It runs its AI runs inline with `process_run` |
| 5 | `queue_rescore` in [src/scores.py](src/scores.py#L184) | `rescore_after` (rubric, service, and `score.*` setting changes in [src/app.py](src/app.py)); `POST /rubric/recompute` with `force`; the scheduler's step `rescore`; the rescore job itself, when a request arrived while it worked ([src/scores.py](src/scores.py#L300)) | `{"rescore": true, "force"}` | none (dict) | `RescoreCompanies` | `process_rescore` in [src/scores.py](src/scores.py#L205) |

In every row the producer and the consumer are the same app, `andexor-carmen-api`. That is what decision 11 objects to.

### 3.2 Work that is slow today and has no message at all

The hourly scheduler (`run_scheduler`, the Cron Trigger and `POST /api/v1/scheduler/run`) does these steps inline, in
one invocation:

| Step | What it does | Slow? |
| --- | --- | --- |
| `end_agreements`, `stop_stuck_runs`, `stop_stuck_imports`, `apply_pending` | Database work only | No |
| `queue_due_proposals`, `rescore` | Send messages (rows 4 and 5 above) | No |
| `uptime_checks` | Fetches the website of every lead and prospect that is due, at most `FETCHES_AT_ONCE` at a time | **Yes.** Outside sites, each with its own time limit |
| `renewal_alerts` | One email for each agreement that is due | Grows with the number of agreements |
| `daily_digest` | Builds and sends one email | Short, but an outside call |

### 3.3 What the consumers rely on from Cloudflare Queues

| Today | Used for | RabbitMQ equivalent |
| --- | --- | --- |
| `message.attempts > 1` | "This is a repeat": a repeat may take over its own cancelled claim (`claim_job`, `redelivered`) | The `redelivered` flag of the delivery, and the `x-delivery-count` header that a quorum queue adds |
| `message.id` | The holder of the rescore claim, the same in every delivery of one message | The `message_id` property, set by the producer service (a UUID) |
| `message.retry()` | A run whose failure could not be recorded | `basic_nack(requeue=True)` |
| `message.ack()` | Everything else | `basic_ack` |
| `max_retries` 1 | At most one redelivery | Queue argument `x-delivery-limit` 2, then the dead letter queue |

## 4. Findings that shape the plan

1. **Cloudflare has no virtual machines, and no storage that keeps a broker's data.** Its nearest product is
   Cloudflare Containers, which runs a Docker image on a disk that is new at every start. By decision 12 the plan
   starts there and is designed for that disk (section 9). Below, "the host" means that container, and later a VM.
2. **A Worker cannot use `pika`.** `pika` needs ordinary sockets and a connection that stays open. So the Worker calls
   a producer service on the host over HTTPS (decision 7), and only the services on the host speak the Advanced
   Message Queuing Protocol (AMQP).
3. **Only the messaging moves** (decision 13). The problem is slow delivery, and nothing else. Every piece of work
   stays in the Worker, in the `process_*` function it is in today. A consumer service takes a message and calls one
   endpoint of the API, and that endpoint runs the same function the `queue` method runs now.
4. **The UI already does not wait for work.** Every route that starts queued work answers 202 as soon as the message
   is sent (section 8.1, group B). What a person waits for today is the result, and most of that wait is the delivery
   delay this plan removes. Two routes still do slow work inside the request (group C); they are the UI's real
   2-second problem, and they are fixed by sending a command.
5. **Some work takes longer than 30 seconds, and that limit is the platform's.** A Worker may continue for about 30
   seconds after it has answered (measured here, discovery D2 of `specs/009-ai-runs/spec.md`). No Python library
   changes that, and neither would Rust or Go: the limit belongs to the Worker, not to the language. Run times on the
   preview, read on 2026-12-05 from `GET /api/v1/ai/models/stats` (averages for each model; the samples are small):

   | Work | Runs | Average time |
   | --- | --- | --- |
   | Research, real models (six models) | 1 to 4 each | 15 s, 32 s, 34 s, 38 s, 76 s, 211 s |
   | Scoring, Jev | 10 | 1 s |
   | Scoring, other real models (three models) | 1 to 2 each | 5 s, 25 s, 102 s |
   | Research, the stub (the pipeline) | 343 | 0.4 s |
   | Scoring, the stub (the pipeline) | 431 | 0.8 s |

   The 102 seconds are GLM-5.3 (`@cf/zai-org/glm-5.3`), and they are typical. Four more scoring runs on 2026-12-05,
   one after another: 81 s, 93 s, 151 s, 189 s. It writes 11,000 to 14,000 output tokens for one scoring call, at
   about 140 tokens a second, and the two longest runs made the call twice (double the input tokens). The time is
   the model's own; the queue delivered each run in 1 to 2 seconds.

   So "answer the consumer at once and finish in the background" works for scoring by Jev and for the stub, and
   cuts off research with every real model but one. Ed chose way C of decision O5: long work is made of steps that
   each fit.
6. **Decision 11 is only partly met by this.** With the work in the Worker, `andexor-carmen-api` still sends a command
   and, through the consumer's call, carries it out. Dividing the API is a separate, later question; section 8.2
   keeps what was found.
7. **Where the time goes: for real work, in the model, not in the delivery.** All 806 runs on the preview, read on
   2026-12-05 through the API. Wait is from the moment a run was due (stored, or its research finished) to the
   moment the consumer claimed it; work is from the claim to the end.

   | Runs | Count | Wait: median, 90th percentile, longest | Work: median, longest |
   | --- | --- | --- | --- |
   | Research, real models | 14 | 2.9 s, 6.1 s, 6 s | 34 s, 211 s |
   | Scoring, Jev | 8 | 2.7 s, 7.1 s, 7 s | 1.0 s, 1.1 s |
   | Scoring, other real models | 8 | 1 to 12 s | 5 s to 189 s |
   | Research, the stub (the pipeline) | 343 | 0.6 s, 5.7 s, 53 s | 0.4 s, 1 s |
   | Scoring, the stub (the pipeline) | 431 | 0.5 s, 5.3 s, 93 s | 0.9 s, 1 s |

   Of 804 waits, 269 were over 2 seconds, 21 over 10 seconds, and 2 over 60 seconds; every wait over 12 seconds was a
   pipeline run. So the delivery delay is real in two places: the rare long wait, which is what makes the smoke test
   slow, and short work such as scoring by Jev, where a wait of 3 seconds comes before 1 second of work. For
   research by a real model the delivery is under a tenth of the time, and a faster broker would not be noticed.
   Imports, proposals, and rescoring store no start of delivery and are not in this table; issue 228 holds their
   waits.

## 5. Target architecture

For one kind of message, here `ResearchCompany`. Every kind has the same shape and shares none of the parts.

```text
andexor-carmen-api (Worker)          the host, localhost only                  andexor-carmen-api (Worker)
---------------------------          ------------------------                  ---------------------------
POST .../runs  (202 to the person)
  store the run, marked due
  call the producer  --HTTPS-->  carmen-research-company-producer
                                   check the class, publish, wait for the
                                   broker's confirm, answer 202
                                        |
                                 exchange carmen.command.research-company
                                        |
                                 queue    carmen.command.research-company
                                        |
                                 carmen-research-company-consumer (1..n)
                                   1. read and check the message
                                   2. call the command's endpoint  --HTTPS-->  POST /api/v1/commands/research-company
                                                                                 process_run(...), as today
                                   3. ack
```

- The Worker reaches a producer through its binding to the container. Each producer has its own port; nothing on
  the host listens on the public internet. On a VM later, the same call goes through a Cloudflare Tunnel.
- The services on the host hold no provider key, no database access, and no business rule. They move messages.
- Every call from a consumer carries the `message_id` and whether the delivery is a repeat, and the endpoint holds the
  claim and the guards that exist today (`claim_job`, `ai_run.status`, `import_batch.started_at`), so a call that
  comes twice does and pays nothing more.
- The endpoint claims the step, answers 202 at once, and the consumer acknowledges then (decision O5, way C). The
  step runs in the Worker after the answer and is held well under 30 seconds.
- Diagrams, drawn in `doc/uml/images` by `./plantuml.sh`: `doc/uml/rabbitmq-components.puml` (the parts of one
  kind) and one sequence diagram for each command of section 6.2, `doc/uml/rabbitmq-sequence-<slug>.puml`.

## 6. Messages: commands and events

### 6.1 Are there events today?

No. Every message on the queue today is a command: "do this". Nothing is published as an event, in or out:

- **In:** `create_lead` and `add_facts` come from other Workers over a Service Binding or `POST /api/v1/machine/*`.
  Both are commands, and both are synchronous.
- **Out:** only email. The timeline and the change log record what happened, but in the database, for a person.

But the code holds several events in disguise: places where one part knows what must happen next in another part
and commands it directly. Each is a candidate for a real event.

| What happens (the event) | Today | Who would react |
| --- | --- | --- |
| A research run finished | `start_waiting` sends the scoring messages from inside the consumer | Start the waiting scoring; continue a proposals job |
| A scoring run finished | `process_run` applies the result itself | Apply it; continue a proposals job |
| A one-time agreement was completed | The edit route and the scheduler call `queue_proposals` | Propose services |
| The scoring rules changed (rubric, service, `score.*` setting) | `rescore_after` | Rescore the companies |
| An import finished; a rescoring failed for good | Inline | Tell the person by email |

Recommendation: commands first, because they are what exists and what the 1 second target is about. Add an event
only where a fact has, or will soon have, more than one reader, and add them one at a time. The first two worth
having are `ResearchFinished` and `ScoringFinished`: they remove the consumer that is also a producer (row 2 of 3.1)
and let a proposals job be a chain of short reactions instead of one job of up to 12 minutes. Open decision O4.

### 6.2 The catalogue

A command is named verb then object. An event is named object then past participle. One class each, never shared.

| Class | Kind | Body | Replaces |
| --- | --- | --- | --- |
| `ResearchCompany` | command | `run_id` | `{"run_id"}` for a research run |
| `ScoreCompany` | command | `run_id` | `{"run_id"}` for a scoring run |
| `ImportCompanies` | command | `import_id` | `{"import_id"}` |
| `ProposeServices` | command | `agreement_id`, `fresh`, `at`, and for a chosen run `chosen_run_id`, `test`, `by` | `{"proposal_agreement_id", ...}` |
| `RescoreCompanies` | command | `force` | `{"rescore": true, "force"}` |
| `CheckWebsiteUptime` | command | `company_id` | The scheduler's inline fan-out, and the inline fetch of `POST /companies/{id}/uptime` |
| `SendRenewalAlert` | command | `agreement_id`, `end_date` | The scheduler's inline loop |
| `SendDailyDigest` | command | `date` | The scheduler's inline step |
| `ResearchFinished` | event | `run_id`, `status` | See 6.1 |
| `ScoringFinished` | event | `run_id`, `status` | See 6.1 |

Research and scoring are two classes because they are two kinds of work: research is slow and searches the web,
scoring is quick, and they will be scaled apart.

### 6.3 The form of a message

- The body is the class as JSON, UTF-8, written with `json.dumps(..., indent=2, sort_keys=True)`.
- Properties: `content_type` `application/json`, `type` the class name, `message_id` a UUID, `timestamp`, `app_id` the
  name of the producer service, `delivery_mode` 2 (kept on disk), and a header `schema_version`.
- Each class is one Pydantic model in one module of the new repository, used by that kind's producer and consumer
  and by nothing else. The producer's REST body is the same class, so a message that does not fit is refused with 400
  before it reaches the broker.
- A body holds ids and a few flags, never a record: the consumer reads the record from the API, which is the one
  source of it.

## 7. RabbitMQ topology and names

One rule: every name says what the thing is for. The slug of a class is its name in lowercase with hyphens
(`research-company`). The environment appears only in the virtual host and in user names.

| Thing | Name | Notes |
| --- | --- | --- |
| Virtual hosts | `carmen-prod`, `carmen-prev` | One in each environment's own broker, named so that a screen or a log always says which environment it is. Created with the default queue type `quorum`. The default virtual host `/` stays empty |
| Exchange of a command | `carmen.command.<slug>` | Type `direct`, durable. One per command |
| Queue of a command | `carmen.command.<slug>` | Quorum, durable, bound with the routing key `<slug>`, `x-delivery-limit` 2 |
| Exchange of an event | `carmen.event.<slug>` | Type `fanout`, durable. One per event |
| Queue of an event's reader | `carmen.event.<slug>.<what-the-reader-does>` | For example `carmen.event.research-finished.start-scoring`. One per reader, owned by the reader |
| Dead letter exchange (DLX) and dead letter queue (DLQ) | The queue's name plus `.dead`, for both | One pair per queue. `dead-letter-strategy` `at-least-once`. No consumer: a message here is a fault a person looks at, and the monitor alerts on a count above 0 |
| Users | `ed` (tag `administrator`); `carmen-<slug>-producer-<env>` (may write to its one exchange); `carmen-<slug>-consumer-<env>` (may read its one queue); `carmen-monitor` (tag `monitoring`) | The `guest` user is deleted. A service cannot touch another kind's exchange or queue, by permission, not by convention |
| Services (supervised processes) | `carmen-<slug>-producer`, `carmen-<slug>-consumer-<n>` | One codebase directory per kind, one process each |
| Connections | The service's name, set with the client property `connection_name` | The management screen then says who is connected |
| Channels | Not named | One connection per process, one channel per consumer, one confirm-mode channel per producer. A `pika` channel is never shared between threads |
| Priorities | Not used at first | Quorum queues have 32 strict priorities from RabbitMQ 4.3 with no queue argument. With a queue per kind, a long job of one kind no longer holds up another, which is today's real problem. Convention if needed later: 8 for work a person waits on, 4 normal, 1 for pipeline and scheduler work |
| One at a time | `x-single-active-consumer` on `carmen.command.rescore-companies` | Rescoring must not run twice at once; `claim_job` still guards it in the API |

The topology is a definitions file per kind in the new repository, loaded by the broker at start. It is declarative,
so loading it twice changes nothing. No service declares anything by itself.

### 7.1 The tutorials, and which patterns we need

| Tutorial | Pattern | Verdict |
| --- | --- | --- |
| 2 Work Queues | Durable queue, manual acknowledgement, `prefetch_count` 1, several workers on one queue | **Yes, for every command.** One message, done once, by one of the instances of its consumer |
| 3 Publish/Subscribe | `fanout` exchange, every reader's queue gets a copy | **Yes, for every event.** One exchange per event, one queue per reader |
| 7 Publisher Confirms | The broker confirms a publish | **Yes, in every producer service**, with `mandatory`, so a message that reached no queue is an error |
| 4 Routing | One `direct` exchange, the key picks the queue | **No.** One exchange that carries several kinds is the generic highway of decision 5. With an exchange per class there is nothing left to route |
| 5 Topics | One `topic` exchange, patterns in keys | **No**, for the same reason. If a read-only tap of everything is wanted for debugging later, it is one more binding on each exchange, and no service depends on it |
| 6 Remote procedure call | Reply queue, correlation id | **No.** A waiting caller is what decision 8 ends. Results are stored and read later |

## 8. Dividing andexor-carmen-api

### 8.1 Which routes the UI needs, and which must be answered synchronously

The API has 86 routes. Grouped by who calls them and whether the caller must wait. "Expected fast" is from reading the
code, not from measurement; discovery D3 measures every route.

**A. For the UI, synchronous, and the caller must wait for the answer** (expected fast)

| Routes | Why the caller must wait |
| --- | --- |
| Every `GET`: lists and single records of companies, contacts, activities, tasks, deals, agreements, documents, services, rubric, answers, facts, runs, imports, proposals, notifications, uptime, settings, models, reports, `/today`, `/me`, `/me/preferences`, `/srt`, `/users` | The screen shows the answer |
| Every create, edit, and delete of one record (`POST`, `PATCH`, `DELETE` on the records above), archive and unarchive | The caller needs the new id, or the refusal (400, 403, 409) that the person acts on |
| `PUT /companies/{id}/answers`, `POST /runs/{id}/apply`, `POST /runs/{id}/facts/decide`, `PATCH /runs/{id}`, `POST /companies/{id}/facts/automatic` | A person's decision; the screen shows the new scores at once |
| `POST /agreements/{id}/renewal` | The 409 "already approved" must reach the person |
| `PATCH /settings`, `PATCH /rubric/{id}`, `PATCH /services/{id}` | The edit is answered at once. The rescoring that follows is already asynchronous |
| `POST /imports/preview` | The person maps the columns from the answer |
| `POST /companies/{id}/documents`, `GET /documents/{id}/content` | The bytes travel in the request and the answer |

**B. For the UI, asynchronous already** (answered 202, the screen reads the result later)

| Route | Becomes |
| --- | --- |
| `POST /companies/{id}/runs`, `POST /companies/{id}/runs/research-and-score` | `ResearchCompany`, `ScoreCompany` |
| `POST /imports` | `ImportCompanies` |
| `POST /agreements/{id}/proposals` | `ProposeServices` |
| `POST /rubric/recompute` | `RescoreCompanies` |

**C. Synchronous today, but the work can pass 2 seconds: to be made asynchronous**

| Route | What is slow | Plan |
| --- | --- | --- |
| `POST /companies/{id}/uptime` | Fetches the company's website inside the request | Answer 202, send `CheckWebsiteUptime` |
| `POST /scheduler/run` | Runs every step inline, with the uptime fan-out and the emails | Answer 202 after the database steps; the slow steps become commands |
| `DELETE /imports/{id}` (undo) | Deletes every untouched company of an import; grows with the import | Measure; a command `UndoImport` if it passes 2 seconds |
| `POST /imports/preview`, document upload, the reports | Grow with the size of the file or the data | Measure; they stay synchronous while under 2 seconds at the allowed sizes |

**D. Not for the UI**

| Route | Caller |
| --- | --- |
| `POST /machine/leads`, `POST /machine/facts` | Other Workers. Synchronous, short |
| `POST /scheduler/run` | The pipeline and test scripts |
| `/api/openapi.json`, `/api/docs` | Developers |
| New: one endpoint per command (8.3) | The consumer services on the host |

The rule, with its guardrail: a route answers inside 2 seconds or answers 202. The smoke test already sees every call
(`tools/contract_check.py`); it records the time of each and fails for a route that is not a 202 and took more than
2 seconds.

### 8.2 What stays, and what could leave later

By decision 13 nothing leaves now: all work, every provider key, and all database access stay in the Worker.

For the later question of dividing the API (decision 11), this is what the code says today. The line would be drawn
where the database is: only the API touches D1, and every guarded batch stays whole inside one endpoint. What could
leave is work that waits on the outside (model calls, page fetches, uptime checks) or drives a loop (imports,
rescoring). What could not: records, settings, score arithmetic, the change log, and email, which needs a binding
that exists only in a Worker. Not planned.

### 8.3 The refactoring this needs here

1. **One send function per command**, each calling its own producer: `send_research_company(env, run_id)` and so on.
   Each of today's five `RUNS.send` sites keeps its own failure handling. A test fails for a send outside them.
2. **One endpoint per command**, `POST /api/v1/commands/<slug>`, with `@action(MACHINE)`, the command's class as its
   body (`@takes`), a `response_model`, and a smoke test call. It runs today's `process_*` function unchanged. This
   is the "two doors" pattern the machine methods and the scheduler already use: the `queue` method stays as the
   other door while both transports run.
3. **A mark for every command, and a sweep for each** (section 9.2). Runs, imports, rescoring, and proposals have
   their marks. Each sweep sends again what is marked due and has not been taken.
4. **The slow routes of 8.1 C** answer 202 and send a command.
5. **Access:** the consumers call with a Cloudflare Access service token, which already has the role `MACHINE`. Today
   the token is allowed on the preview alone, so production needs its own (a line in `MANUAL-TASKS.md`).
6. **The rules that name the queue:** the constitution, `CLAUDE.md`, and specs 009, 013, 051, 078, 084, 099, and 100.
   A constitution amendment and a spec, by pull request.

## 9. The host, the broker, and its storage

### 9.1 What Cloudflare can host

Cloudflare has no virtual machines. What it has is Cloudflare Containers: a Docker image that Cloudflare runs, started
and reached through a Durable Object of a Worker. By decision 12 this is the first host. What it gives and what it
does not:

| Point | Cloudflare Containers |
| --- | --- |
| Size | Up to 4 vCPU, 12 GiB memory, 20 GB disk for one instance |
| Running time | No fixed limit. An instance stops when it is idle (configurable), on a deploy, and when Cloudflare moves it off a host |
| Disk | **Ephemeral.** Every start is a fresh disk from the image. Nothing written while running survives a stop |
| Reaching it from the API | A binding of the Worker, straight to a port of the container. No Tunnel and no public address |
| Reaching the API from it | Ordinary outbound HTTPS |
| Between two container instances | No private network that this plan can rely on (discovery D8). So the broker and every service that talks to it on localhost are in the same instance |
| Packaging | A Docker image, so Docker is now required, not optional |
| Admin access | The management screen through a Worker route behind Cloudflare Access; a shell through Wrangler's SSH for Containers |

### 9.2 Storage: what the ephemeral disk means

A broker with durable queues wants a real disk with a working `fsync` that is still there after a restart.

| Option | Suitable? | Why |
| --- | --- | --- |
| The container's own disk | For running, yes. For keeping, no | Fast and local, but gone at every stop |
| Container snapshots | No | Point-in-time, immutable, and tied to one image. A broker writes all the time |
| R2 through FUSE | No | Object storage. No real `fsync` or rename, and Cloudflare's own page says not to expect disk-like speed |
| D1, KV, Durable Object storage | No | Not file systems |
| A block volume on a VM at another provider | Yes | The later move (decision 12), not the start |

So on Cloudflare the answer to "which storage can we connect" is: none that keeps the broker's data. The plan does
not fight that. It makes the broker's data not worth keeping:

- **The database is the durable record of work that is due, and the broker is only the fast way to hand it out.** A
  message carries ids. Every command already has, or gets, a mark in D1 that says "this is due" (`ai_run.status`
  `QUEUED`, `import_batch.started_at`, `rescore.requested`, `agreement.proposals_due_at`), set in the same batch as the
  change that makes it due.
- **A sweep sends again what is marked due and has not been taken.** Today the scheduler does this hourly, which is
  too slow for this purpose. Each command gets its own sweep on a short interval (about a minute), and the take in
  the API makes a message that arrives twice harmless.
- **So a restart of the broker costs a delay of about a minute for the messages that were waiting, and loses
  nothing.** With a disk this would be zero, which is what the later move to a VM buys.

This is weaker than a broker on a real disk, and it should be said plainly: until the move, RabbitMQ here is a fast
dispatcher, not a store. What should trigger the move: restarts that are frequent (D6), a queue that regularly holds
more than the sweep can resend in time, or a need for more than one instance's 4 vCPU. Decision 14 accepts this.

### 9.3 The image

One image per environment, built in the new repository, deployed as `andexor-carmen-services-prod` and
`andexor-carmen-services-prev`. Each environment therefore has its own broker, and the preview cannot reach
production at all.

- Base: Debian 13, x86-64. RabbitMQ and Erlang from apt, from Team RabbitMQ's repositories, as
  `https://www.rabbitmq.com/docs/install-debian` describes: the signing key in
  `/usr/share/keyrings/com.rabbitmq.team.gpg`, the `deb1.rabbitmq.com` and `deb2.rabbitmq.com` repositories for
  `rabbitmq-server`, the Erlang packages the page lists, then `rabbitmq-server`. Versions are pinned in the
  Dockerfile. Target RabbitMQ 4.3 or later.
- `rabbitmq-plugins enable --offline rabbitmq_management rabbitmq_prometheus`.
- Python with `uv`, and each service in its own directory with its own locked environment.
- A process supervisor is the container's first process. It starts the broker, waits until it answers, then starts
  each producer and each consumer as its own process, and restarts one that exits without touching the others. On
  SIGTERM or SIGINT it stops the producers first (so the API's sends fail cleanly and the marks stay), lets each
  consumer finish or give back its message, then stops the broker, and exits 0, with a forced exit after a few
  seconds and repeated signals ignored.
- The node name is fixed in the image (`RABBITMQ_NODENAME`), because the data directory is named after it.
- To verify before calling the image done: start it, send one SIGINT, and confirm that each process logs its
  shutdown and no container is left.

The same image runs unchanged on a VM with Docker, with `/var/lib/rabbitmq` on a volume. That is the whole move to
another provider later.

### 9.4 Configuration

`/etc/rabbitmq/rabbitmq.conf`, in the image:

```ini
listeners.tcp.1 = 127.0.0.1:5672
management.tcp.ip = 127.0.0.1
management.tcp.port = 15672
definitions.import_backend = local_filesystem
definitions.local.path = /etc/rabbitmq/definitions.d
consumer_timeout = 1800000
disk_free_limit.absolute = 1GB
vm_memory_high_watermark.relative = 0.4
```

`consumer_timeout` (30 minutes, the default) is how long a consumer may hold a message unacknowledged. It is above the
longest single piece of work. The memory mark is lower than usual because the services share the instance.

### 9.5 The admin user

The disk is new at every start, so a user made by hand with `rabbitmqctl` would be gone after the first restart.
Every user, Ed included, is therefore in the definitions that the broker loads at start:

1. Ed makes a password and its hash once, on his own machine: `rabbitmqctl hash_password '<password>'` (or the
   equivalent in the image). Only the hash goes into the definitions; the password is never in a repo, an image, or
   a log.
2. The definitions hold the user `ed` with the tag `administrator` and full rights on the virtual host, and no user
   `guest`.
3. Ed opens the management screen through its Worker route, signs in to Cloudflare Access, and then signs in with
   this user.

The only secrets in the container are those of messaging: the passwords of the broker's service users and the
Access service token of the consumers. The Worker gives them to the container at start, from the Secrets Store.
The definitions hold the users' hashes.

## 10. The services on the host (new repository)

Per kind: one directory, one producer, one consumer, one class, one definitions file, their tests. Python, `uv`,
strict Pyright from the first commit, `pika`. A new FastAPI app starts at version 1.0.0.

**A producer service** has one route. It checks the body against its class (400 otherwise), publishes with
`mandatory` on a confirm-mode channel, and answers 202 only after the broker confirmed. A publish that is not
confirmed or not routed is answered 503 with a code, so the API's own handler acts.

**A consumer service** handles each delivery in this order, each step with its own handler:

| Step | On failure |
| --- | --- |
| Decode the bytes as UTF-8 and parse the JSON (also catching `RecursionError`) | Log the `message_id` and a bounded part of the body; `basic_reject(requeue=False)`: straight to the dead letter queue. Take the next message |
| Check it against the class | The same. A badly formed message is never retried and never stops the queue |
| Call the command's endpoint in the API | A cause that will not change (the API says 4xx): log it, acknowledge. A cause that may pass (the network, a 5xx): `basic_nack(requeue=True)`; after the second delivery the broker moves it to the dead letter queue |
| Anything not foreseen | Caught at the top of the callback, logged with its type, the step, and the ids; treated as a cause that may pass. The process never dies from a message |
| Acknowledge | Logged; the broker redelivers, and the API's claim makes the repeat harmless |

Also, for every service:

- With `pika`'s `BlockingConnection`, work that holds the callback for minutes stops the heartbeats, and the broker
  closes the connection. The work runs in a worker thread and acknowledges through
  `connection.add_callback_threadsafe`. This is a known pattern, and no reason for another library.
- It handles SIGTERM and SIGINT: stop taking messages, let the one in hand finish or give it back, close, exit 0,
  with a forced exit after about 5 seconds and repeated signals ignored. The supervisor starts it again when it
  exits.
- It reconnects with a growing wait when the broker or the network goes away.
- Logs are JSON lines to standard output, which Cloudflare collects, each with the service, the step, the `message_id`, the ids of the records, and
  what was and was not done. Never a secret.
- Secrets arrive as environment variables from the Secrets Store, and each process is given only its own.

## 11. How it breaks

| What goes wrong | What happens | What a person sees |
| --- | --- | --- |
| A badly formed message is in a queue | Its consumer rejects it to its dead letter queue and takes the next one. No other kind has that queue or that process | An alert on that dead letter queue |
| One consumer service crashes or is stopped | Its queue fills; every other kind works on. The broker gives back the message it held | That one kind of work waits; an alert on queue depth |
| One producer service is down | The API's send for that kind fails, and its handler acts as it does today when `RUNS.send` fails: the run is failed, or the mark is put back for the scheduler | That kind of start fails with its reason; the others work |
| The broker or the whole VM is down | Every send fails and is handled as above. The API, the UI, and all records work on | Background work waits or fails with its reason |
| The container restarts (a deploy, an idle stop, a move by Cloudflare) | Expected, and it empties every queue. Each command's sweep sends again what is marked due and not taken; work that was in hand is taken over or ended as stuck | A delay of about a minute for waiting work |
| A deploy of one service | Restarts the whole instance, the broker with it, because they share an image. Handled as a restart | The same delay, for every kind. This is the price of one instance, and it ends with the move to a VM |
| The same message is delivered twice | The API's claim on "take" makes the second delivery do and pay nothing | Nothing |
| A consumer dies while the Worker works on its call | The message comes again; the endpoint sees a repeat and takes over its own claim (`redelivered`, spec 084), as it does today for a delivery that was cut off | Nothing, or one failed run |
| The API answers 5xx or cannot be reached | Given back; after the second delivery, to the dead letter queue | An alert |
| Two starts of the same work at the same moment | The same guards as a double delivery | Nothing |
| An event is not published after its change was stored | The mark in the database stays set, and the scheduler's sweep publishes it later | A delay |
| A queue grows without bound | A length limit with `reject-publish`: the producer answers 503 and the API handles it as "producer down" | Failed starts and an alert |
| The pipeline runs while the VM is down | The smoke test fails | A red check |
| The host is a single point of failure | Accepted for now, by decision 1. An outage delays work and loses no record | Work waits |
| All kinds share one instance's CPU and memory | A kind that runs hot can slow the others; a process out of memory restarts the instance | Slower background work; the trigger for the move to a VM |

## 12. Discoveries

None of these holds up the planning, and none has a fixed length.

| # | Question | How |
| --- | --- | --- |
| D1 | Can a Python Worker call a port of a container through its binding, and how long does the hop take? | A trial route on the preview |
| D2 | What is the delay from the API's send to the consumer's first line? Target: about 1 second at the 99th percentile | The same message through Queues and through RabbitMQ, a few hundred times |
| D3 | Which routes take more than 2 seconds today? | Workers observability for the preview, every route, by percentile |
| D4 | How small must a step be? One model call cannot be divided, so a step is sized so that its one call fits, for each model in use | Timed runs on the preview for each model, with fewer questions or searches in a call until it fits |
| D6 | How often does a container instance restart when nothing is deployed, and how long until the broker and the services answer again? | Counted once the image runs on the preview |
| D7 | Can an instance be kept awake all day, and what does that cost a month? | The same, with the bill |
| D8 | Can one container instance open a TCP connection to another? If so, each service could have its own instance | A two-instance trial |

## 13. Order of work

Carmen itself comes first: it has to be fully working in the next days, with time to use and adjust it before the
Small Business Expo on 2026-12-16. This plan is planning only for now, and the move may wait until after that date.
Nothing below is started without Ed's word.

1. Close the open decisions.
2. Freeze the design: one sweep of this file for consistency by a fresh reader, then a constitution amendment and a
   spec here.
3. Build the image with RabbitMQ and the admin user, and run it on the preview (section 9). Run the discoveries.
4. One kind end to end on the preview, the simplest first: `CheckWebsiteUptime`. Then one kind at a time; each is its
   own change in both repositories.
5. Production, kind by kind. Add before you remove: the `queue` method and the queue bindings stay until every kind
   has run on RabbitMQ in production.
6. Remove the Cloudflare queues and the `queue` method.

## 14. Open decisions

| # | Decision | State |
| --- | --- | --- |
| O1 | The host | Closed (Ed): Cloudflare Containers. A VM at AWS or GCP later, with the same image |
| O2 | RabbitMQ from apt or in Docker | Closed by O1: an image is required, and RabbitMQ is installed in it from apt |
| O3 | One broker for both environments, or one each | Recommended: one container application and one broker per environment |
| O4 | Which events to introduce, and when | Recommended: commands first; then `ResearchFinished` and `ScoringFinished` |
| O5 | How work longer than 30 seconds is carried, with the work staying in the Worker (finding 5) | Closed (Ed, 2026-12-05): way C. See below |
| O6 | Name of the new repository | Recommended: `andexor-carmen-services` |
| O7 | A restart empties the queues; a sweep per command resends what is due | Closed (Ed): accepted |
| O8 | Provider keys in the container | Closed (Ed): not needed. Only messaging moves |
| O9 | PlantUML diagrams: now and here, or later in the new repository | Closed (Ed, 2026-12-05): here and now, in `doc/uml` with the prefix `rabbitmq-`, apart from the generated `erd-` files. Two so far: the parts of one kind, and the sequence of one command. They move with the plan |

### O5 in detail

The person is not part of this choice: the UI has its 202 before any of it happens.

| Way | What it is | For | Against |
| --- | --- | --- | --- |
| A. The consumer waits | The endpoint does the work inside the request and answers when it is done. The consumer acknowledges then | One behavior for every kind. A message is acknowledged only when its work is stored, so a crash loses nothing. Works for any length | A service holds a connection open for as long as the work takes. D4 must confirm that a Worker allows it |
| B. Answer at once, finish in the background | The endpoint claims the work, answers 202, and continues after the answer. The consumer acknowledges at once | Nothing waits on anything | Cut off at about 30 seconds: today that ends research with almost every real model. Work that is cut off is found only by the stuck sweep |
| C. B for short work, and long work made short | B, plus research split into steps that each fit in 30 seconds | Nothing waits, and nothing is cut off | The largest change: research becomes a chain of messages |

Ed chose C. What it means for the design:

- Every endpoint of a command claims its step in one statement, answers 202 at once, and does the step after the
  answer. Nothing holds a request open.
- A step has a time limit well under the platform's 30 seconds (a setting; about 20 seconds to start with), and the
  call to the model carries that limit. A step that passes it fails as itself, with its own message, and is never
  left to be cut off silently.
- One call to a model cannot be divided. So long work is split before the call: research into steps of a few
  searches or one topic each, scoring into groups of questions. Each step stores its result and sends the command
  for the next one. Discovery D4 finds the step size for each model.
- A model that cannot finish the smallest step inside the limit is not used for this work.
- A step that was cut off all the same is still marked due in the database, and the sweep sends it again.
- Whether each step is its own message class, or one class sent once per step, is decided with the design of the
  steps. Either way it has its own exchange, queue, producer, and consumers.
  