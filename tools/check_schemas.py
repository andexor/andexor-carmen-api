#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins <ed@andexor.net>
"""Load every migration in db/carmen, in order, into an in-memory SQLite database and run
constraint smoke tests. Exit non-zero on any failure. Run from the repo root."""
import pathlib
import re
import sqlite3
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
failures = 0


def expect(con: sqlite3.Connection, sql: str, should_fail: bool, label: str) -> None:
    global failures
    try:
        con.execute(sql)
        failed = False
    except Exception:
        failed = True
    ok = failed == should_fail
    failures += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def message(con: sqlite3.Connection, sql: str) -> str:
    try:
        con.execute(sql)
        return ""
    except sqlite3.Error as e:
        return str(e)


def check(label: str, ok: bool) -> None:
    global failures
    failures += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


sys.path.insert(0, str(ROOT / "tools"))
import build_schema
import migrate

build_schema.need_sqlite()
c = sqlite3.connect(":memory:")

files = migrate.migrations()
for version, name, path in files:
    c.executescript(path.read_text() + migrate.record(version, name, path))  # what migrate.py sends
tables = c.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
trig = c.execute("select count(*) from sqlite_master where type='trigger'").fetchone()[0]
print(f"carmen: loaded, {tables} tables, {trig} triggers")

# Every SRT domain used by a trigger must exist in srt.
used = {r[0].split(" not in ")[1].split("'")[0] for r in c.execute("select sql from sqlite_master where type='trigger'") if " not in " in r[0]}
have = {r[0] for r in c.execute("select distinct domain from srt")}
for d in sorted(used - have):
    failures += 1
    print(f"  [FAIL] trigger domain {d} missing from srt")
# A domain whose codes are in an API answer and in no column (specs/127-pending-data/spec.md) is marked in its migration
# with the line "-- SRT domain of an answer: X". It has no trigger, and a column may not hold it.
answers = {m for _, _, path in files for m in re.findall(r"^-- SRT domain of an answer: ([A-Z_]+)$", path.read_text(), re.MULTILINE)}
for d in sorted(answers - have):
    failures += 1
    print(f"  [FAIL] srt domain of an answer {d} has no codes in srt")
for d in sorted(answers & used):
    failures += 1
    print(f"  [FAIL] srt domain of an answer {d} is held by a column")
for d in sorted(have - used - answers):
    failures += 1
    print(f"  [FAIL] srt domain {d} is not enforced by any trigger")

# A company's sites and its stage are its properties' (specs/126-properties/spec.md); every company has a primary
# property, of kind NO_WEBSITE while its website is not known (migration 0086).
check("a company has no website, domain, or stage of its own", not {"website", "domain", "stage", "disqualified_reason", "logo_key"} & {r[1] for r in c.execute("PRAGMA table_info(company)")})
expect(c, "INSERT INTO company(id) VALUES('c1')", False, "company accepted")
expect(c, "INSERT INTO property(id,company_id,website,domain,kind,stage,is_primary) VALUES('pa','c1','https://acme.example','acme.example','OWN_DOMAIN','LEAD',1)", False, "primary property with a website accepted")
expect(c, "INSERT INTO company(id,name) VALUES('c2','Acme Two')", False, "company with only a name accepted")
expect(c, "INSERT INTO property(id,company_id,kind,stage,is_primary) VALUES('p2','c2','NO_WEBSITE','LEAD',1)", False, "primary property with no website accepted")
expect(c, "INSERT INTO property(id,company_id,kind,stage) VALUES('p3','c2','OWN_DOMAIN','LEAD')", True, "property of a kind with a website but no website rejected")
expect(c, "INSERT INTO property(id,company_id,website,kind,stage) VALUES('p3','c2','https://b.example','NO_WEBSITE','LEAD')", True, "property of kind NO_WEBSITE with a website rejected")
expect(c, "INSERT INTO property(id,company_id,website,domain,kind,stage) VALUES('p3','c2','https://b.example','b.example','PLATFORM_PAGE','LEAD')", True, "platform page with a domain rejected")
expect(c, "INSERT INTO property(id,company_id,kind,stage,is_primary) VALUES('p3','c2','NO_WEBSITE','LEAD',1)", True, "second primary property rejected")
expect(c, "UPDATE property SET website='https://acme-two.example', domain='acme-two.example', kind='OWN_DOMAIN' WHERE id='p2'", False, "a website fills the property with no website")
expect(c, "INSERT INTO property(id,company_id,website,domain,kind,stage) VALUES('p3','c2','https://acme.example/x','acme.example','OWN_DOMAIN','LEAD')", True, "duplicate domain rejected")
expect(c, "INSERT INTO company(id,name) VALUES('C4','Upper')", True, "uppercase id rejected")
expect(c, "UPDATE property SET stage='prospect' WHERE id='pa'", True, "lowercase stage rejected (SRT)")
expect(c, "UPDATE property SET stage='HOT' WHERE id='pa'", True, "unknown stage rejected (SRT)")
expect(c, "UPDATE property SET stage='PROSPECT' WHERE id='pa'", False, "PROSPECT accepted")
expect(c, "UPDATE company SET fit_score=72, need_score=64, recommendation='REACH_OUT' WHERE id='c1'", False, "scores accepted")
expect(c, "INSERT INTO company(id,name,source,source_ref) VALUES('c5','Ref','API','r-1'), ('c6','Ref','API','r-1')", True, "two companies from one source record rejected")
expect(c, "UPDATE company SET fit_score=101 WHERE id='c1'", True, "score above 100 rejected")
expect(c, "INSERT INTO contact(id,company_id) VALUES('p0','c1')", True, "contact with neither name nor email rejected")
expect(c, "INSERT INTO contact(id,company_id,email,is_primary) VALUES('p1','c1','a@acme.example',1)", False, "contact with only an email accepted")
expect(c, "INSERT INTO contact(id,company_id,name,is_primary) VALUES('p2','c1','Bea',1)", True, "second primary contact rejected")
expect(c, "INSERT INTO deal(id,property_id,name,engagement_model) VALUES('d1','pa','Site rebuild','RETAINER')", False, "deal accepted")
expect(c, "INSERT INTO deal(id,property_id,name,engagement_model) VALUES('d2','pa','X','HOURLY')", True, "unknown engagement model rejected (SRT)")
expect(c, "INSERT INTO agreement(id,property_id,type,status) VALUES('a1','pa','MSA','DRAFT')", False, "MSA accepted with only property and type")
expect(c, "INSERT INTO agreement(id,property_id,parent_agreement_id,type,engagement_model,amount_cents,amount_period) VALUES('a2','pa','a1','SOW','RETAINER',150000,'MONTHLY')", False, "SOW under the MSA accepted")
expect(c, "INSERT INTO agreement(id,property_id,parent_agreement_id,type) VALUES('a3','pa','a3','SOW')", True, "agreement as its own parent rejected")
expect(c, "DELETE FROM agreement WHERE id='a1'", True, "deleting an MSA that has a SOW rejected")
expect(c, "UPDATE agreement SET renewal_policy='APPROVAL', end_basis='SIGNED_CONTRACT', term_months=12 WHERE id='a2'", False, "renewal policy, end basis, and term accepted")
expect(c, "UPDATE agreement SET renewal_policy='FOREVER' WHERE id='a2'", True, "unknown renewal policy rejected (SRT)")
expect(c, "UPDATE agreement SET end_basis='HANDSHAKE' WHERE id='a2'", True, "unknown end basis rejected (SRT)")
expect(c, "UPDATE agreement SET term_months=0 WHERE id='a2'", True, "term of zero months rejected")
check("an agreement has no renewal policy until one is chosen", c.execute("SELECT renewal_policy FROM agreement WHERE id='a1'").fetchone()[0] is None)
# What an agreement of one status needs is held by the table (migration 0067).
expect(c, "UPDATE agreement SET terminated_at='2026-12-01' WHERE id='a1'", True, "a termination date on a draft rejected")
expect(c, "UPDATE agreement SET status='ACTIVE' WHERE id='a1'", True, "an active agreement with no renewal policy rejected")
expect(c, "UPDATE agreement SET status='ACTIVE', renewal_policy='ONE_TIME' WHERE id='a1'", True, "an active agreement with no end basis rejected")
expect(c, "UPDATE agreement SET status='ACTIVE', renewal_policy='ONE_TIME', end_basis='INTERNAL_DECISION' WHERE id='a1'", True, "an internal decision with no reason rejected")
expect(c, "UPDATE agreement SET status='ACTIVE', renewal_policy='AUTO_RENEW', end_basis='SIGNED_CONTRACT', end_date='2027-01-01' WHERE id='a1'", True, "an automatic renewal with an end date rejected")
expect(c, "UPDATE agreement SET status='ACTIVE', end_date='2027-01-01' WHERE id='a2'", False, "a complete active agreement accepted")
expect(c, "UPDATE agreement SET term_months=NULL WHERE id='a2'", True, "a renewal on approval with no term rejected")
check("the auto_renews flag is gone", "auto_renews" not in [r[1] for r in c.execute("PRAGMA table_info(agreement)")])
expect(c, "DELETE FROM company WHERE id='c1'", True, "deleting a company that has agreements rejected")
expect(c, "DELETE FROM property WHERE id='pa'", True, "deleting a property that has agreements rejected")
# A question and its services (specs/109-question-services/spec.md). 203 is a NEED question of one service.
q203 = "00000000-0000-4000-8000-000000000203"
check("the service of a question is gone from its row", "service_id" not in [r[1] for r in c.execute("PRAGMA table_info(rubric_criterion)")])
check("every seeded NEED question has a service", c.execute("SELECT COUNT(*) FROM rubric_criterion q WHERE section='NEED' AND NOT EXISTS (SELECT 1 FROM rubric_criterion_service WHERE criterion_id=q.id)").fetchone()[0] == 0)
# The review of the seeded questions (migration 0063, specs/113-question-review/spec.md).
check("the FIT questions about a budget or a provider name their services, and the others are general", c.execute("SELECT COUNT(DISTINCT q.id), COUNT(*) FROM rubric_criterion_service l JOIN rubric_criterion q ON q.id=l.criterion_id WHERE q.section='FIT' AND q.active=1").fetchone() == (5, 13))
check("the seeded offerings are 27, under every service", c.execute("SELECT COUNT(*), COUNT(DISTINCT service_id) FROM service_offering").fetchone() == (27, 8))
check("every link of a question to an offering counts: the question is about its service", c.execute("SELECT COUNT(*) FROM rubric_criterion_offering l JOIN service_offering o ON o.id=l.offering_id WHERE NOT EXISTS (SELECT 1 FROM rubric_criterion_service s WHERE s.criterion_id=l.criterion_id AND s.service_id=o.service_id)").fetchone()[0] == 0)
check("a question is in the score unless it says otherwise", [r[4] for r in c.execute("PRAGMA table_info(rubric_criterion)") if r[1] == "scored"] == ["1"])
check("the review keeps five questions out of the score and retires two", c.execute("SELECT SUM(scored = 0), SUM(active = 0) FROM rubric_criterion").fetchone() == (5, 2))
check("no active question rests on a retired fact key", c.execute("SELECT COUNT(*) FROM rubric_criterion q JOIN enrichment_key k ON k.key=q.enrichment_key WHERE q.active=1 AND k.active=0").fetchone()[0] == 0)
expect(c, f"DELETE FROM rubric_criterion_service WHERE criterion_id='{q203}'", True, "deleting the last service of a NEED question rejected")
expect(c, f"INSERT INTO rubric_criterion_service(criterion_id,service_id) VALUES('{q203}','web-hosting')", False, "second service of a question accepted")
expect(c, f"DELETE FROM rubric_criterion_service WHERE criterion_id='{q203}'", True, "deleting every service of a NEED question at once rejected")
expect(c, f"UPDATE rubric_criterion_service SET service_id='technical-seo' WHERE criterion_id='{q203}' AND service_id='web-hosting'", True, "changing a link rejected")
expect(c, f"DELETE FROM rubric_criterion_service WHERE criterion_id='{q203}' AND service_id='web-development'", False, "replacing the service of a NEED question accepted: add first, then remove")
expect(c, f"INSERT INTO rubric_criterion_service(criterion_id,service_id) VALUES('{q203}','no-such-service')", True, "link to an unknown service rejected")
expect(c, "INSERT INTO rubric_criterion(id,section,prompt) VALUES('r1','FIT','General')", False, "FIT question with no service accepted")
expect(c, "UPDATE rubric_criterion SET section='NEED' WHERE id='r1'", True, "changing a question with no service to NEED rejected")
expect(c, "INSERT INTO rubric_criterion_service(criterion_id,service_id) VALUES('r1','web-hosting')", False, "FIT question with a service accepted")
expect(c, "UPDATE rubric_criterion SET section='NEED' WHERE id='r1'", False, "changing a question with a service to NEED accepted")
expect(c, "UPDATE rubric_criterion SET scored=2 WHERE id='r1'", True, "scored other than 0 or 1 rejected")
expect(c, "DELETE FROM rubric_criterion WHERE id='r1'", True, "deleting a question that has services rejected")
expect(c, "INSERT OR REPLACE INTO rubric_criterion(id,section,prompt) VALUES('r1','NEED','Replaced')", False, "replacing a question that has services accepted: it keeps them")
check("the question kept its service", c.execute("SELECT COUNT(*) FROM rubric_criterion_service WHERE criterion_id='r1'").fetchone()[0] == 1)
check("the answers still point at the rebuilt table", [r[2] for r in c.execute("PRAGMA foreign_key_list(rubric_answer)")].count("rubric_criterion") == 1 and not c.execute("PRAGMA foreign_key_check").fetchall())
# An answer is a property's (specs/126-properties/spec.md): one for a property and a question, and another property of
# the same company answers the same question for itself.
expect(c, "INSERT INTO property(id,company_id,website,domain,kind,stage,is_primary) VALUES('pb','c1','https://shop.acme.example','shop.acme.example','OWN_SUBDOMAIN','LEAD',0)", False, "a second property of one company accepted")
expect(c, "INSERT INTO rubric_answer(property_id,criterion_id,value,points) VALUES('pa','00000000-0000-4000-8000-000000000101','YES',1.0)", False, "manual answer accepted")
expect(c, "INSERT INTO rubric_answer(property_id,criterion_id,value,points) VALUES('pa','00000000-0000-4000-8000-000000000101','NO',0.0)", True, "second answer in effect for one criterion of a property rejected")
expect(c, "INSERT INTO rubric_answer(property_id,criterion_id,value,points) VALUES('pb','00000000-0000-4000-8000-000000000101','NO',0.0)", False, "another property's answer to the same criterion accepted")
expect(c, "INSERT INTO rubric_answer(property_id,criterion_id,value,points) VALUES('no-such-property','00000000-0000-4000-8000-000000000102','NO',0.0)", True, "an answer of an unknown property rejected")
expect(c, "INSERT INTO fact_cleared(property_id,key) VALUES('pa','cms'), ('pb','cms')", False, "two properties of one company clear the same fact")
expect(c, "INSERT INTO rubric_cleared(property_id,criterion_id) VALUES('pa','00000000-0000-4000-8000-000000000102'), ('pb','00000000-0000-4000-8000-000000000102')", False, "two properties of one company clear the same question")
# Every decision about who holds a property is in its history, written by triggers (spec 126, "Found sites and ownership").
expect(c, "INSERT INTO property(id,company_id,website,domain,kind,stage,ownership,ownership_change_reason) VALUES('pf','c1','https://found.example','found.example','OWN_DOMAIN','LEAD','UNCONFIRMED','Found by research')", False, "found property accepted")
expect(c, "UPDATE property SET ownership='MAYBE' WHERE id='pf'", True, "ownership outside PROPERTY_OWNERSHIP rejected")
expect(c, "UPDATE property SET ownership_held_at='2026-12-20T00:00:00Z', ownership_change_source='PERSON', ownership_change_reason='Ask the owner' WHERE id='pf'", False, "hold accepted")
expect(c, "UPDATE property SET ownership='CONFIRMED', company_id='c2', ownership_held_at=NULL, ownership_change_source='PERSON', ownership_change_reason='Same phone number' WHERE id='pf'", False, "confirm and move accepted")
check("the ownership history has the first row, the hold, and the move", c.execute("SELECT group_concat(coalesce(from_ownership,'-') || '>' || to_ownership || ':' || held || ':' || coalesce(from_company_id,'-') || '>' || company_id || ':' || source, ' ') FROM (SELECT * FROM property_ownership_history WHERE property_id='pf' ORDER BY rowid)").fetchone()[0] == "->UNCONFIRMED:0:->c1:AUTOMATIC UNCONFIRMED>UNCONFIRMED:1:->c1:PERSON UNCONFIRMED>CONFIRMED:0:c1>c2:PERSON")
check("the ownership hand-off columns are empty", c.execute("SELECT COUNT(*) FROM property WHERE ownership_change_source IS NOT NULL OR ownership_change_reason IS NOT NULL").fetchone()[0] == 0)
expect(c, "UPDATE property_ownership_history SET reason='x' WHERE property_id='pf'", True, "change of an ownership history row rejected")
expect(c, "DELETE FROM property_ownership_history WHERE property_id='pf'", True, "delete of an ownership history row rejected")
expect(c, "INSERT INTO ai_model(id,provider,model_id,label) VALUES('m1','CLAUDE','x','No job')", True, "model that can neither research nor score rejected")
m1 = "00000000-0000-4000-8000-000000000001"
m2 = "00000000-0000-4000-8000-000000000002"
m3 = "00000000-0000-4000-8000-000000000006"
expect(c, f"INSERT INTO ai_run(id,property_id,run_trigger,kind,ai_model_id) VALUES('run-r1','pa','MANUAL','RESEARCH','{m1}')", False, "research run accepted")
expect(c, f"INSERT INTO ai_run(id,property_id,run_trigger,kind,ai_model_id,input_run_id) VALUES('run-r2','pa','MANUAL','RESEARCH','{m2}','run-r1')", True, "research run with an input run rejected")
for i, m in enumerate((m1, m2, m3)):
    expect(c, f"INSERT INTO ai_run(id,property_id,run_trigger,kind,ai_model_id,input_run_id,fit_score,need_score) VALUES('run-s{i}','pa','MANUAL','SCORING','{m}','run-r1',70,60)", False, f"scoring run {i + 1} of 3 on one dossier accepted")
    expect(c, f"INSERT INTO ai_run_answer(ai_run_id,criterion_id,value,points,probability) VALUES('run-s{i}','00000000-0000-4000-8000-000000000101','YES',1.0,0.9)", False, f"answer for scoring run {i + 1} accepted")
expect(c, "INSERT INTO ai_run_fact(id,ai_run_id,key,value,decision) VALUES('f1','run-r1','cms','WordPress','MAYBE')", True, "unknown fact decision rejected (SRT)")
expect(c, "INSERT INTO app_user(id,email) VALUES('u1','ed@example.com')", False, "first user accepted")
check("first user is ADMIN", c.execute("SELECT role FROM app_user WHERE id='u1'").fetchone()[0] == "ADMIN")
expect(c, "INSERT INTO app_user(id,email) VALUES('u2','b@example.com')", False, "second user accepted")
check("second user defaults to READER", c.execute("SELECT role FROM app_user WHERE id='u2'").fetchone()[0] == "READER")
expect(c, "UPDATE app_user SET role='MEMBER' WHERE id='u2'", False, "READER raised to MEMBER")
expect(c, "UPDATE app_user SET role='OWNER' WHERE id='u2'", True, "unknown role rejected (SRT)")
expect(c, "INSERT INTO company(id,name) VALUES('cp1','Phone Co')", False, "company for phone test accepted")
expect(c, "INSERT INTO contact(id,company_id,name,phone) VALUES('ph1','cp1','A','5551234567')", False, "first contact with a phone accepted")
expect(c, "INSERT INTO contact(id,company_id,name,phone) VALUES('ph2','cp1','B','5551234567')", False, "second contact with the same phone accepted (index not unique)")
check("contact phone index exists and is not unique", (c.execute("SELECT sql FROM sqlite_master WHERE name='contact_phone_idx'").fetchone() or [""])[0].startswith("CREATE INDEX"))
expect(c, f"INSERT INTO ai_run(id,property_id,run_trigger,kind,ai_model_id) VALUES('run-d1','pa','MANUAL','RESEARCH','{m1}')", False, "run for timing test accepted")
check("duration_ms is NULL before the run finishes", c.execute("SELECT duration_ms FROM ai_run WHERE id='run-d1'").fetchone()[0] is None)
expect(c, "UPDATE ai_run SET started_at='2026-11-21T14:03:05.123Z' WHERE id='run-d1'", False, "run started")
expect(c, "UPDATE ai_run SET finished_at='2026-11-21T14:05:19.623Z' WHERE id='run-d1'", False, "run finished")
check("duration_ms is set from the timestamps (134500 ms)", c.execute("SELECT duration_ms FROM ai_run WHERE id='run-d1'").fetchone()[0] == 134500)
expect(c, "UPDATE ai_run SET model_ms=-1 WHERE id='run-d1'", True, "negative model_ms rejected")
expect(c, "INSERT INTO deal(id,property_id,name,created_at) VALUES('dt1','pa','Timing test','2026-11-01T00:00:00.000Z')", False, "deal for timing test accepted")
check("total_deal_time is NULL while the deal is open", c.execute("SELECT total_deal_time FROM deal WHERE id='dt1'").fetchone()[0] is None)
expect(c, "UPDATE deal SET stage='NEGOTIATION' WHERE id='dt1'", False, "deal moved to NEGOTIATION")
check("total_deal_time is still NULL after a non-closing stage", c.execute("SELECT total_deal_time FROM deal WHERE id='dt1'").fetchone()[0] is None)
expect(c, "UPDATE deal SET closed_at='2026-11-03T12:00:00.000Z', stage='WON' WHERE id='dt1'", False, "deal moved to WON")
check("total_deal_time is 216000 s (2.5 days) when WON", c.execute("SELECT total_deal_time FROM deal WHERE id='dt1'").fetchone()[0] == 216000)
expect(c, "INSERT INTO deal(id,property_id,name,created_at) VALUES('dt2','pa','Timing test 2','2026-11-01T00:00:00.000Z')", False, "second deal for timing test accepted")
expect(c, "UPDATE deal SET stage='LOST' WHERE id='dt2'", False, "deal moved to LOST with no closed_at")
check("closed_at is stamped and total_deal_time set when LOST", c.execute("SELECT closed_at IS NOT NULL AND total_deal_time > 0 FROM deal WHERE id='dt2'").fetchone()[0] == 1)
expect(c, "INSERT INTO enrichment_fact(id,property_id,key,value) VALUES('ef1','pa','has_website','YES')", False, "fact with only a key and value accepted")
expect(c, "INSERT INTO enrichment_fact(id,property_id,key,value,notes) VALUES('ef2','pa','website_up_to_date','NO','Last updated 2019; old WordPress theme')", False, "fact with a note accepted")
expect(c, "INSERT INTO company(id,name,source) VALUES('cs1','Expo Co','SBE-2026-ATLANTA')", False, "company with the SBE-2026-ATLANTA lead source accepted")
expect(c, "INSERT INTO task(id,title) VALUES('t1','Call back')", False, "task with only a title accepted")
expect(c, "UPDATE task SET status='DONE' WHERE id='t1'", True, "DONE without completed_at rejected")
expect(c, "INSERT INTO document(id,company_id,agreement_id,file_name,content_type,size_bytes,sha256,r2_key) VALUES('doc1','c1','a1','msa.pdf','application/pdf',10,'ab','c1/doc1')", False, "document accepted")
expect(c, "INSERT INTO activity(id,company_id,kind) VALUES('act1','c1','TWEET')", True, "unknown activity kind rejected (SRT)")

# Migration 0002 (issue #12).
expect(c, "INSERT INTO property(id,company_id,kind,stage) VALUES('rt1','cs1','NO_WEBSITE','LEAD')", False, "property holding a soon-retired stage accepted")
expect(c, "UPDATE srt SET active=0 WHERE domain='PROPERTY_STAGE' AND code='LEAD'", False, "LEAD retired")
expect(c, "UPDATE property SET disqualified_reason='x', stage='LEAD' WHERE id='rt1'", False, "unchanged retired code does not block an update")
expect(c, "INSERT INTO property(id,company_id,kind,stage) VALUES('rt2','cs1','NO_WEBSITE','LEAD')", True, "retired code rejected on insert")
expect(c, "UPDATE property SET stage='LEAD' WHERE id='pa'", True, "retired code rejected when a row changes to it")
expect(c, "UPDATE srt SET active=1 WHERE domain='PROPERTY_STAGE' AND code='LEAD'", False, "LEAD restored")
expect(c, "UPDATE deal SET stage='NEGOTIATION' WHERE id='dt1'", False, "closed deal reopened")
check("reopening clears closed_at and total_deal_time", c.execute("SELECT closed_at IS NULL AND total_deal_time IS NULL FROM deal WHERE id='dt1'").fetchone()[0] == 1)
expect(c, "UPDATE ai_run SET finished_at=NULL WHERE id='run-d1'", False, "run finish time cleared")
check("clearing finished_at clears duration_ms", c.execute("SELECT duration_ms IS NULL FROM ai_run WHERE id='run-d1'").fetchone()[0] == 1)
names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
check("the four foreign key indexes exist", {"activity_contact_id_idx", "activity_deal_id_idx", "enrichment_fact_ai_run_id_idx", "rubric_answer_ai_run_id_idx"} <= names)
# Constitution, principle V: an index is named with the full name of its table, then its columns in
# order, then _idx, or _uq when it is unique. One with a condition adds one word for it before the ending.
misnamed: list[str] = []
for name, table, sql in c.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name"):
    made = re.match(r"CREATE (UNIQUE )?INDEX \S+ ON \S+\s*\((.*?)\)(\s+WHERE\b)?", sql, re.S | re.I)
    columns = [re.sub(r"\s+(ASC|DESC|COLLATE \w+)", "", column.strip(), flags=re.I) for column in made.group(2).split(",")] if made else []
    start, ending = f"{table}_{'_'.join(columns)}_", "uq" if made and made.group(1) else "idx"
    word = "[a-z0-9]+_" if made and made.group(3) else ""  # the one word for a condition
    if not re.fullmatch(f"{re.escape(start)}{word}{ending}", name):
        misnamed.append(f"{name} should be {start}{'<condition>_' if word else ''}{ending}")
check("every index is named by its table and its columns", not misnamed)
for line in misnamed:
    print(f"    {line}")
check("schema_migration lists every migration", [r[0] for r in c.execute("SELECT version FROM schema_migration ORDER BY version")] == [m[0] for m in files])

# Migration 0003 (issue #20): an SRT violation names the rejected value.
check("SRT error on insert names the rejected value", message(c, "INSERT INTO property(id,company_id,kind,stage) VALUES('sv1','cs1','NO_WEBSITE','HOT')") == "SRT violation: property.stage value 'HOT' is not in PROPERTY_STAGE")
check("SRT error on update names the rejected value", message(c, "UPDATE property SET stage='HOT' WHERE id='pa'") == "SRT violation: property.stage value 'HOT' is not in PROPERTY_STAGE")
old = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'srt%' AND sql NOT LIKE '%quote(NEW.%'")]
check(f"every SRT trigger names the rejected value ({old or 'none left out'})", not old)

# Every "-- SRT domain: X" comment has its pair of triggers, and every SRT trigger has a comment.
# A column that a later migration dropped (company.stage, migration 0086) keeps its comment in the earlier file.
columns = {(t, r[1]) for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'") for r in c.execute(f"PRAGMA table_info({t})")}
commented = {t for base in build_schema.bases() for t in build_schema.srt_columns(base.read_text()) if t[:2] in columns}
enforced: set[tuple[str, str, str]] = set()
for trigger, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'srt\\_%\\_ins' ESCAPE '\\'"):
    m = re.search(r"INSERT ON (\w+)\s+WHEN NEW\.(\w+) .*?domain='([A-Z_]+)'", sql, re.S)
    if m:
        enforced.add((m.group(1), m.group(2), m.group(3)))
    else:
        where = next((path.name for _, _, path in files if f"CREATE TRIGGER {trigger} " in path.read_text()), "an unknown file")
        check(f"SRT trigger {trigger} is in the standard form", False)
        print(f"    What happened: the schema has a trigger named {trigger}, but this check could not read from its")
        print("      SQL which table, column, and SRT domain it enforces, so it cannot confirm that the column is protected.")
        print(f"    Where: the trigger is created in db/carmen/{where}.")
        print("    Why: SRT triggers are generated by tools/build_schema.py and are never written by hand. Either this one")
        print("      was written by hand in a .base.sql file, or the trigger template (TRIGGERS in tools/build_schema.py)")
        print("      was changed and the pattern that reads it (re.search in tools/check_schemas.py) was not changed with it.")
        print("    Fix: if it was written by hand, remove it from the .base.sql file, put a '-- SRT domain: X' comment on")
        print("      the column's line instead, and run ./tools/build_schema.sh. If the template was changed, change the")
        print("      pattern in tools/check_schemas.py to match the new template.")
missing, extra = sorted(commented - enforced), sorted(enforced - commented)
failures += len(missing) + len(extra)
print(f"  [{'PASS' if not (missing or extra) else 'FAIL'}] SRT domain comments match the SRT triggers ({len(commented)} columns)")
for k in missing:
    print(f"    comment without triggers: {k}")
for k in extra:
    print(f"    triggers without a comment: {k}")

# Built files are current, and a migration already on main has not changed.
for base in build_schema.bases():
    out = build_schema.built(base)
    rel = out.relative_to(ROOT).as_posix()
    ref, on_main = build_schema.frozen()
    if rel in on_main:
        r = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True)
        check(f"{rel} is unchanged from {ref}", r.stdout == out.read_text())
        r = subprocess.run(["git", "show", f"{ref}:{base.relative_to(ROOT).as_posix()}"], cwd=ROOT, capture_output=True, text=True)
        check(f"{base.name} is unchanged from {ref}", r.stdout == base.read_text())
    elif rel in build_schema.BUILT_EARLIER:
        check(f"{rel} is kept as it was built", out.exists())
    else:
        check(f"{rel} is up to date (run ./tools/build_schema.sh)", out.exists() and out.read_text() == build_schema.build(base.read_text()))
        removed = build_schema.unmarked_removals(base.read_text())
        check(f"{base.name} removes nothing that running code may read", not removed)
        for statement in removed:
            print(f"    {statement}: add the line '-- Unused since #<pull request>: <what>' once that code is live, or remove it later")

# The rule above, tried on what it must refuse and what it must allow.
for label, sql, refused in (
    ("a dropped table", "DROP TABLE company;", True),
    ("a dropped column", "ALTER TABLE company DROP COLUMN city;", True),
    ("a dropped column without the word", "ALTER TABLE company DROP city;", True),
    ("a rename", "ALTER TABLE company RENAME TO firm;", True),
    ("a marked removal", "-- Unused since #12: city\nALTER TABLE company DROP COLUMN city;", False),
    ("a table the migration made itself", "CREATE TEMP TABLE aside AS SELECT 1;\nDROP TABLE aside;", False),
    ("an added column and a dropped trigger", "ALTER TABLE company ADD COLUMN x TEXT;\nDROP TRIGGER t;", False),
):
    check(f"{label} is {'refused' if refused else 'allowed'}", bool(build_schema.unmarked_removals(sql)) == refused)

# tools/migrate.py plans from schema_migration alone.
check("nothing pending when every migration is applied", migrate.pending({m[0] for m in files}, files) == [])
check("a new migration is pending", [m[0] for m in migrate.pending({m[0] for m in files[:-1]}, files)] == [files[-1][0]])
for label, applied in (("a gap in applied versions", {1, 3}), ("a version the repo does not have", {m[0] for m in files} | {files[-1][0] + 1})):
    try:
        migrate.pending(applied, files)
        check(f"{label} is rejected", False)
    except SystemExit:
        check(f"{label} is rejected", True)

# tools/migrate.py stops for a file that is not what a database was given.
cursor = c.execute("SELECT * FROM schema_migration")
rows = [dict(zip([column[0] for column in cursor.description], row)) for row in cursor.fetchall()]
check("an applied migration that matches its file is accepted", migrate.changed(rows, files) == [])
check("an applied migration that differs from its file is refused", migrate.changed([{**row, "checksum": "0" * 64} for row in rows if row["checksum"]], files) != [])

# The diagrams in doc/uml must be what gen_erd.py would write now.
import gen_erd

expected = gen_erd.render_all()
actual: dict[str, str] = {p.name: p.read_text() for p in (ROOT / "doc" / "uml").glob("erd-*.puml")} if (ROOT / "doc" / "uml").is_dir() else {}
stale = sorted(n for n in expected if actual.get(n) != expected[n]) + sorted(n for n in actual if n not in expected)
failures += len(stale)
print(f"  [{'PASS' if not stale else 'FAIL'}] E/R diagrams in doc/uml are current ({len(expected)} files)")
for n in stale:
    print(f"    stale, missing, or unexpected: {n} (run ./tools/build_schema.sh)")

# Every enrichment hint on a rubric question must be a key in enrichment_key.
unknown = [r[0] for r in c.execute("SELECT enrichment_key FROM rubric_criterion WHERE enrichment_key IS NOT NULL AND enrichment_key NOT IN (SELECT key FROM enrichment_key)")]
failures += len(unknown)
print(f"  [{'PASS' if not unknown else 'FAIL'}] every rubric enrichment hint is a known key")
for k in unknown:
    print(f"    unknown hint: {k}")
expect(c, "INSERT INTO enrichment_key(key,label,value_type) VALUES('x_test','X','COLOUR')", True, "unknown enrichment value type rejected (SRT)")
expect(c, "INSERT INTO enrichment_fact(id,property_id,key,value) VALUES('ef3','pa','brand_new_key','anything')", False, "fact with a key not in enrichment_key accepted (keys stay open)")

print("ALL PASS" if failures == 0 else f"{failures} FAILURE(S)")
sys.exit(1 if failures else 0)
