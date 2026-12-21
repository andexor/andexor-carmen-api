-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: pending_codes.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.


-- Pending work of a company (specs/127-pending-data/spec.md): work that Carmen has started or will start by itself, whose
-- data has not arrived yet. Nothing stores it: it is read from the runs, the properties, and the agreements when it is
-- asked for. These are the codes of its answer and of the company list's filter pending.
-- SRT domain of an answer: PENDING_STATE
-- SRT domain of an answer: PENDING_KIND
-- SRT domain of an answer: PENDING_REASON
-- SRT domain of an answer: PENDING_FIELD
INSERT INTO srt (domain, code, label, description, sort_order) VALUES
  ('PENDING_STATE', 'PENDING', 'Pending', 'The company has work whose data has not arrived yet', 1),
  ('PENDING_STATE', 'NOT_PENDING', 'Not pending', 'The company has no work whose data has not arrived yet', 2),
  ('PENDING_KIND', 'RESEARCH_RUN', 'Research run', 'A research run whose facts and found sites are applied to the property, not finished', 1),
  ('PENDING_KIND', 'SCORING_RUN', 'Scoring run', 'A scoring run whose answers and scores are applied to the property, not finished', 2),
  ('PENDING_KIND', 'FIRST_SCORE', 'First score', 'A property with a website, no score, and no run, which Carmen researches and scores once by itself', 3),
  ('PENDING_KIND', 'FOUND_SITES', 'Found sites', 'The sites a research run found, not yet checked and added as properties of the company', 4),
  ('PENDING_KIND', 'LOGO', 'Logo', 'The icon of the property''s website, not yet looked for', 5),
  ('PENDING_KIND', 'UPTIME', 'Uptime', 'The daily checks of the property''s website, until it has the number of checks in uptime.window_days', 6),
  ('PENDING_KIND', 'PROPOSALS', 'Service proposals', 'The service proposals of a completed one-time agreement, not yet sent', 7),
  ('PENDING_REASON', 'QUEUED', 'Queued', 'On the queue; it starts when the queue delivers it, usually within seconds', 1),
  ('PENDING_REASON', 'RUNNING', 'Running', 'Started and not finished', 2),
  ('PENDING_REASON', 'AFTER_RESEARCH', 'After research', 'A scoring run that starts when the research it scores has finished', 3),
  ('PENDING_REASON', 'DAILY_BUDGET', 'Daily AI budget', 'Today''s AI budget (ai.daily_budget_usd) has no room for it; it starts when a day has room, from 00:00 UTC', 4),
  ('PENDING_REASON', 'DAILY_CAP', 'Daily cap', 'Today''s automatic research runs have reached auto_run.daily_cap; it starts when a day has room, from 00:00 UTC', 5),
  ('PENDING_REASON', 'SWITCH_OFF', 'Automatic runs off', 'The setting auto_run.switch is OFF, so Carmen starts no run by itself', 6),
  ('PENDING_REASON', 'NO_MODEL', 'No model', 'No enabled model can research, or none can score, so Carmen starts no run by itself', 7),
  ('PENDING_REASON', 'NEXT_SCHEDULER_RUN', 'Next scheduler run', 'The hourly scheduler run does it, at the time given at the earliest', 8),
  ('PENDING_REASON', 'NEXT_CHECK', 'Next check', 'The site is checked once a day; the next check is at the time given at the earliest', 9),
  ('PENDING_FIELD', 'FACTS', 'Facts', 'The facts of the property', 1),
  ('PENDING_FIELD', 'PROPERTIES', 'Properties', 'The properties of the company: research finds more sites of the company', 2),
  ('PENDING_FIELD', 'ANSWERS', 'Answers', 'The answers to the rubric questions of the property', 3),
  ('PENDING_FIELD', 'SCORES', 'Scores', 'The Fit, Need, and recommendation of the property and of the company', 4),
  ('PENDING_FIELD', 'LOGO', 'Logo', 'The logo of the property', 5),
  ('PENDING_FIELD', 'UPTIME', 'Uptime', 'The fact uptime_percent of the property', 6),
  ('PENDING_FIELD', 'PROPOSALS', 'Service proposals', 'The service proposals of the agreement', 7);
