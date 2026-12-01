# Feature Specification: The preview works as production does

**Feature Branch**: `168-prev-like-prod`

**Created**: 2026-12-01

**Status**: Implemented

**Input**: Issue #168. Ed, 2026-12-01: "Paid tests (whether for research or scoring or both) should only be skipped in CI/CD runs, but otherwise need to be run in PREV, just like they would run in PROD." Of the `real=true` option: "I want the emails from PREV, just like PROD", with the same rules for the names in `From` and `To` and for the subject as for the digest.

This changes FR-006 of `specs/025-service-proposals/spec.md` (the preview's stub models), FR-005 of `specs/023-weekday-digest/spec.md` and the preview's email rule of `specs/015-scheduler-and-notifications/spec.md` (the preview's stub email).

## User Scenarios and Testing

### User Story 1 - The preview shows what production would do (Priority: P1)

In the preview, completing a one-time agreement researches and scores with real models and sends the proposals email. The digest and the renewal alerts arrive by themselves. No option asks for any of it.

**Independent Test**: complete a one-time agreement on the preview; the runs name real models, and the email arrives from `Carmen PREV` with a subject that starts `PREV: `.

### User Story 2 - The pipeline costs nothing and sends nothing (Priority: P1)

The pipeline pays no model and sends no email, also when the hourly trigger acts later on the test data it left, and nothing it does stops a real message.

## Requirements

- **FR-001**: The preview chooses models and sends email as production does. The variable `PROPOSAL_MODELS` is removed. `EMAIL_PROVIDER` is `CLOUDFLARE` in both environments. The variables that may differ are `EMAIL_FROM`, `EMAIL_SUBJECT_PREFIX`, `ALLOWED_ORIGINS`, `ACCESS_AUD`, `SERVICE_TOKENS_ARE_ADMIN`, and `PIPELINE_MARK`; a unit test fails for any other difference.
- **FR-002**: A preview email is told apart as before and only so: the sender `Carmen PREV <address>` (spec 028), the recipient as `Name <address>`, and the subject prefix `PREV: ` (spec 029).
- **FR-003**: The options `real` of the proposals call and `email` of the scheduler call are removed.
- **FR-004**: An agreement has `pipeline_test`, 0 or 1 (migration 0044). It can be set only when the agreement is created. For a marked agreement, whoever acts on it, its proposals job uses the stub model, and its proposals email and its renewal alert are stubbed.
- **FR-005**: `POST /scheduler/run?pipeline=true` is the pipeline's run. It ends and alerts only marked agreements, so it queues no paid job, and it makes no digest: a stubbed digest would make that day's real one count as sent. Its answer says `SKIPPED` for the digest. Its other steps run as always. `pipeline` with `digest_now` is refused with 400.
- **FR-006**: `pipeline_test` true and `pipeline=true` are accepted only where the variable `PIPELINE_MARK` is `ALLOW`, which it is under `env.preview` alone. Anywhere else they are refused with 400.
- **FR-007**: The smoke test marks every agreement it creates and runs the scheduler with `pipeline=true` alone. A unit test fails when it does not. Every run it starts itself names the stub, as before.
- **FR-008**: The migration marks the agreements that earlier pipeline runs left, by the only titles the smoke test has used (`Smoke MSA`, and `Renewing`, `Ended`, and `Project` before `sched` and digits). An agreement a person made keeps real models and email.
- **FR-009**: `digest_now=true` of the scheduler call makes and sends today's digest at once. `email-test.sh` uses it.
- **FR-010** (Ed: "Make sure all of these testing tricks like the fresh and test parameters are documented in the API docs"): the OpenAPI document explains `fresh`, `pipeline`, `digest_now`, and `pipeline_test`, with the cost and the email of each, and has the section "Testing without surprises". A unit test fails for a true-or-false query parameter with no description.
- **FR-012** (migration 0045; Ed, 2026-12-01: "Go ahead and get rid of all of it in both envs now"): every record that testing made before 2026-12-01T07:17:03Z is removed from both databases, and the AI models that were tried and not kept. Users, settings, the rubric, the services, the fact keys, the code lists, and the models in use stay. Anything made after that moment stays, which protects production until the merge. The stored files of the preview that existed before the cleanup are deleted by hand after the migration has removed their rows; production has none. This removes the records that FR-008 marks, so FR-008 now matters only to a database that had none of them removed.
- **FR-011**: A change to research, scoring, an adapter, a prompt, a model, an email, or a job that uses them is checked with real runs on the preview, and their cost is reported.

## How this breaks

| What goes wrong | What is done |
| --- | --- |
| The hourly trigger ends or alerts for a pipeline agreement days later | FR-004: the mark is on the data |
| The pipeline's scheduler run ends a person's agreement and pays for its job | FR-005; unit test |
| The pipeline's digest stops the real one | FR-005: it makes none; unit test |
| Production is told to stub a message | FR-006; unit tests for the call and the configuration |
| A new smoke test step creates an unmarked agreement | FR-007 |
| The preview's hourly run now sends test data to the recipient | Meant: that is what production does. The recipient is the setting `digest.recipient`, and no email goes to a prospect or customer |
| A rescoring that the pipeline started fails | It is a real failure of the preview, and its email is sent |
| The pipeline calls `real` or `email`, or an old queue message holds `real` | The names are ignored; an old message runs as a job of its agreement |
| Something real is added to production before the merge applies the cleanup | FR-012: only what was made before the stated moment is removed |
| The cleanup of files removes a file a new record needs | Only the keys listed before the cleanup are deleted, after their rows are gone |
| The migration is on the preview before the new code | The old code ignores the column |

## Out of Scope

- That a proposals job can use again any recent run, a comparison run too. It is in issue #167, and it matters more now that the preview pays for real runs.

## Manual steps

None.
