# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Andexor Network, Inc.
# Author: Ed Jenkins

"""Unit tests for the scoring engine. Run with ./test-unit.sh."""

import json
import pathlib
import sys
import unittest
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from collections.abc import Mapping  # noqa: E402

import scoring  # noqa: E402

Row = dict[str, Any]
BANDS = {"bands": [{"min": 0, "max": 1, "points": 0.4}, {"min": 2, "max": 250, "points": 1.0}, {"min": 251, "max": None, "points": 0.3}]}
CHOICES = {"choices": [{"code": "NOBODY", "points": 1.0}, {"code": "AGENCY", "points": 0.3}, {"code": "IN_HOUSE", "points": 0}]}


def criterion(id: str, answer_type: str = "YES_NO", weight: int = 1, service: str | None = None, config: Row | None = None, active: int = 1) -> Row:
    return {
        "id": id,
        "section": "NEED" if service else "FIT",
        "service_ids": [service] if service else [],
        "answer_type": answer_type,
        "weight": weight,
        "config_json": json.dumps(config) if config else None,
        "active": active,
    }


def service(id: str, offered: int = 1, active: int = 1) -> Row:
    return {"id": id, "offered": offered, "active": active}


class Points(unittest.TestCase):
    def test_the_points_table(self):
        cases: list[tuple[str, Row | None, object, float | None]] = [
            ("YES_NO", None, "YES", 1.0),
            ("YES_NO", None, "no", 0.0),
            ("YES_NO", {"invert": True}, "YES", 0.0),
            ("YES_NO", {"invert": True}, "NO", 1.0),
            ("YES_NO", None, "MAYBE", None),
            ("YES_NO", None, "", None),
            ("RATING", None, "5", 1.0),
            ("RATING", None, 0, 0.0),
            ("RATING", None, "2", 0.4),
            ("RATING", {"invert": True}, "5", 0.0),
            ("RATING", {"invert": True}, "1", 0.8),
            ("RATING", None, "6", None),
            ("RATING", None, "-1", None),
            ("RATING", None, "high", None),
            ("NUMBER", BANDS, "0", 0.4),
            ("NUMBER", BANDS, "12", 1.0),
            ("NUMBER", BANDS, "250", 1.0),
            ("NUMBER", BANDS, "5000", 0.3),
            ("NUMBER", BANDS, "1.5", 0.0),
            ("NUMBER", BANDS, "-3", 0.0),
            ("NUMBER", None, "12", 0.0),
            ("NUMBER", BANDS, "many", None),
            ("NUMBER", BANDS, "nan", None),
            ("CHOICE", CHOICES, "NOBODY", 1.0),
            ("CHOICE", CHOICES, "AGENCY", 0.3),
            ("CHOICE", CHOICES, "IN_HOUSE", 0.0),
            ("CHOICE", CHOICES, "nobody", None),
            ("CHOICE", None, "NOBODY", None),
            ("ESSAY", None, "YES", None),
        ]
        for answer_type, config, value, expected in cases:
            got = scoring.points(criterion("c", answer_type, config=config), value)
            if expected is None:
                self.assertIsNone(got, f"{answer_type} {value!r}")
            else:
                self.assertIsNotNone(got, f"{answer_type} {value!r}")
                self.assertAlmostEqual(got or 0.0, expected, msg=f"{answer_type} {value!r}")

    def test_damaged_configuration_is_empty(self):
        broken = {**criterion("c", "YES_NO"), "config_json": "{not json"}
        self.assertEqual(scoring.points(broken, "YES"), 1.0)

    def test_configuration_must_suit_the_type(self):
        good = [("YES_NO", None), ("YES_NO", ""), ("YES_NO", '{"invert": true}'), ("NUMBER", json.dumps(BANDS)), ("CHOICE", json.dumps(CHOICES)), ("NUMBER", "{}")]
        bad = [
            ("YES_NO", "{not json"),
            ("YES_NO", "[1]"),
            ("NUMBER", '{"bands": 5}'),
            ("NUMBER", '{"bands": [{"min": "a", "max": 1, "points": 1}]}'),
            ("NUMBER", '{"bands": [{"min": 0, "max": 1, "points": 2}]}'),
            ("NUMBER", '{"bands": [{"min": 0, "max": 1}]}'),
            ("CHOICE", '{"choices": [{"points": 1}]}'),
            ("CHOICE", '{"choices": [{"code": "A", "points": -1}]}'),
            ("CHOICE", '{"choices": ["A"]}'),
        ]
        for answer_type, text in good:
            self.assertTrue(scoring.valid_config(answer_type, text), f"{answer_type} {text}")
        for answer_type, text in bad:
            self.assertFalse(scoring.valid_config(answer_type, text), f"{answer_type} {text}")


class Measured(unittest.TestCase):
    FAST = {**criterion("fast", config={"yes_at": 90}), "enrichment_key": "pagespeed_mobile"}

    def test_a_measured_criterion_is_a_yes_or_no_question_with_a_limit_and_a_fact(self):
        self.assertTrue(scoring.measured(self.FAST))
        self.assertFalse(scoring.measured(criterion("plain")))
        self.assertFalse(scoring.measured({**criterion("no_limit"), "enrichment_key": "pagespeed_mobile"}))
        self.assertFalse(scoring.measured(criterion("no_fact", config={"yes_at": 90})))
        self.assertFalse(scoring.measured({**criterion("rating", "RATING", config={"yes_at": 3}), "enrichment_key": "x"}))

    def test_a_question_with_no_rule_yet_is_not_asked_and_stays_unknown(self):
        up = {**criterion("up", config={"measured": True}), "enrichment_key": "site_reliably_up"}
        self.assertTrue(scoring.measured(up))
        for facts in ({}, {"site_reliably_up": "YES"}, {"site_reliably_up": "99.9"}):
            self.assertIsNone(scoring.from_fact(up, facts))
        self.assertFalse(scoring.measured({**criterion("off", config={"measured": False}), "enrichment_key": "x"}))
        self.assertTrue(scoring.valid_config("YES_NO", json.dumps({"measured": True})))
        self.assertFalse(scoring.valid_config("YES_NO", json.dumps({"measured": "yes"})))
        self.assertFalse(scoring.valid_config("RATING", json.dumps({"measured": True})))

    def test_the_number_decides_yes_or_no(self):
        for value, expected in (("90", "YES"), (100, "YES"), ("89.9", "NO"), ("0", "NO")):
            answer = scoring.from_fact(self.FAST, {"pagespeed_mobile": value})
            assert answer is not None
            self.assertEqual((answer["criterion_id"], answer["value"], answer["probability"]), ("fast", expected, None))
        said = scoring.from_fact(self.FAST, {"pagespeed_mobile": "95"})
        assert said is not None
        self.assertEqual(said["rationale"], "Measured, not judged: the fact pagespeed_mobile is 95, and 90 or more is YES.")

    def test_without_a_number_the_criterion_is_unknown(self):
        for facts in ({}, {"pagespeed_mobile": "fast"}, {"pagespeed_mobile": None}, {"pagespeed_desktop": "95"}):
            self.assertIsNone(scoring.from_fact(self.FAST, facts))
        self.assertIsNone(scoring.from_fact(criterion("plain"), {"pagespeed_mobile": "95"}))

    def test_the_limit_must_be_a_number_on_a_yes_or_no_question(self):
        self.assertTrue(scoring.valid_config("YES_NO", json.dumps({"yes_at": 90})))
        self.assertFalse(scoring.valid_config("YES_NO", json.dumps({"yes_at": "high"})))
        self.assertFalse(scoring.valid_config("RATING", json.dumps({"yes_at": 3})))

    def test_a_measured_answer_scores_like_any_other(self):
        self.assertEqual(scoring.points(self.FAST, "YES"), 1.0)
        self.assertEqual(scoring.points(self.FAST, "NO"), 0.0)


class Offerings(unittest.TestCase):
    """specs/114-offerings/spec.md: an offering has a Need of its own, from the NEED questions about it, and no Fit."""

    def score(self, answers: Row, offerings: list[Row] | None = None, active: int = 1) -> Row:
        def about(id: str, weight: int, *offering_ids: str) -> Row:
            return {**criterion(id, weight=weight, service="web"), "offering_ids": list(offering_ids)}

        criteria = [criterion("f1"), about("n1", 3, "shop", "blog"), about("n2", 1, "shop"), about("n3", 2), {**criterion("f2"), "service_ids": ["web"], "offering_ids": ["shop"]}]
        given = offerings if offerings is not None else [{"id": "shop", "active": 1}, {"id": "blog", "active": 1}, {"id": "forum", "active": 1}]
        return scoring.score(criteria, answers, [{**service("web", active=active), "offerings": given}, service("seo")], {})["offerings"]

    def test_the_need_of_an_offering_is_the_share_of_points_not_earned_over_its_own_questions(self):
        # shop: n1 (3) lost and n2 (1) earned. blog: n1 alone. forum has no question, so no Need.
        self.assertEqual(self.score({"n1": "NO", "n2": "YES"}), {"shop": {"need_score": 75, "confidence": 100}, "blog": {"need_score": 100, "confidence": 100}})
        # Half examined: the confidence says so. A question of the service that names no offering counts for none.
        self.assertEqual(self.score({"n2": "NO", "n3": "NO"}), {"shop": {"need_score": 100, "confidence": 25}})
        # A FIT question about an offering is no part of its Need, and nothing answered is no Need.
        self.assertEqual((self.score({"f2": "NO", "f1": "YES"}), self.score({})), ({}, {}))
        # A link of a question that is not about the service counts for nothing.
        stray = {**criterion("n9", service="seo"), "offering_ids": ["shop"]}
        self.assertEqual(scoring.score([stray], {"n9": "NO"}, [{**service("web"), "offerings": [{"id": "shop"}]}, service("seo")], {})["offerings"], {})
        # An answer that does not suit its question is unknown.
        self.assertEqual(self.score({"n1": "maybe", "n2": "NO"}), {"shop": {"need_score": 100, "confidence": 25}})

    def test_a_retired_offering_and_the_offerings_of_a_retired_service_have_no_need(self):
        answers = {"n1": "NO", "n2": "NO"}
        self.assertEqual(self.score(answers, [{"id": "shop", "active": 0}, {"id": "blog"}]), {"blog": {"need_score": 100, "confidence": 100}})
        self.assertEqual(self.score(answers, active=0), {})
        self.assertEqual(self.score(answers, []), {})

    def test_a_service_with_no_offerings_is_scored_as_before(self):
        plain = scoring.score([criterion("n1", service="web")], {"n1": "NO"}, [service("web")], {})
        self.assertEqual((plain["offerings"], plain["services"]["web"]["need_score"]), ({}, 100))

    def test_the_reason_of_an_offering_is_the_answer_that_shows_the_need_most(self):
        def answer(prompt: str, weight: float, earned: float, value: str = "NO") -> Row:
            return {"id": prompt, "section": "NEED", "weight": weight, "points": earned, "prompt": prompt, "value": value, "answer_type": "YES_NO", "sort_order": 1}

        given = [answer("Small?", 1, 0), answer("Big?", 3, 0), answer("Fine?", 5, 1, "YES"), {**answer("Open?", 9, 0), "points": None, "value": None}]
        self.assertEqual(scoring.need_reason(given), "Big? No.")
        self.assertIsNone(scoring.need_reason([answer("Fine?", 5, 1, "YES")]))  # nothing lost, so no need to explain
        self.assertIsNone(scoring.need_reason([]))


def scored(fit: int | None, need: int | None, confidence: int, recommendation: str) -> Row:
    return {"fit_score": fit, "need_score": need, "confidence": confidence, "recommendation": recommendation}


class Score(unittest.TestCase):
    """specs/110-service-scores/spec.md: a score is always the score of one service."""

    def setUp(self):
        self.criteria = [
            criterion("f1", weight=3),
            criterion("f2", weight=1),
            criterion("f3", "RATING", weight=2),
            criterion("a1", weight=4, service="web"),
            criterion("a2", weight=1, service="web"),
            criterion("b1", weight=2, service="seo"),
        ]
        self.services = [service("web"), service("seo")]

    def score(self, answers: Row, **changes: Any) -> Row:
        return scoring.score(changes.get("criteria", self.criteria), answers, changes.get("services", self.services), changes.get("thresholds", {}))

    def test_nothing_answered(self):
        nothing: Row = {"fit_score": None, "need_score": None, "confidence": None, "recommendation": None, "services": {}, "offerings": {}, "lead_service_id": None, "lead_service_name": None}
        self.assertEqual(self.score({}), nothing)
        # General answers alone score no service: every service would show the same Fit.
        self.assertEqual(self.score({"f1": "YES", "f2": "NO"}), nothing)

    def test_fit_is_weighted_over_answered_criteria_only(self):
        self.assertEqual(self.score({"f1": "YES", "a1": "NO"})["fit_score"], 100)
        self.assertEqual(self.score({"f1": "YES", "f2": "NO", "a1": "NO"})["fit_score"], 75)
        self.assertEqual(self.score({"f1": "NO", "f2": "YES", "f3": "5", "a1": "NO"})["fit_score"], 50)

    def test_each_service_has_its_own_scores_and_the_company_has_those_of_its_lead(self):
        # A need is where the answer is NO: the heavy web question is NO, so web has the need.
        result = self.score({"a1": "NO", "a2": "YES", "b1": "YES"})
        self.assertEqual(result["services"], {"web": scored(None, 80, 45, "MAYBE"), "seo": scored(None, 0, 25, "SKIP")})
        self.assertEqual({key: result[key] for key in scored(0, 0, 0, "")}, result["services"]["web"])
        self.assertEqual(result["lead_service_id"], "web")

    def test_a_fit_question_about_a_service_is_in_the_fit_of_that_service_alone(self):
        # specs/101-service-scores/spec.md, User Story 1.1: no marketing budget does not end the conversation.
        criteria = [
            {**criterion("marketing-budget", weight=3), "service_ids": ["growth", "leads"]},
            {**criterion("technology-budget", weight=3), "service_ids": ["seo"]},
            criterion("fast", weight=3, service="seo"),
            criterion("active", weight=3, service="growth"),
        ]
        services = [{**service("growth"), "name": "Growth", "sort_order": 1}, {**service("leads"), "sort_order": 2}, {**service("seo"), "name": "Search", "sort_order": 3}]
        result = scoring.score(criteria, {"marketing-budget": "NO", "technology-budget": "YES", "fast": "NO"}, services, {})
        self.assertEqual(result["services"]["growth"], scored(0, None, 50, "SKIP"))
        self.assertEqual(result["services"]["leads"], scored(0, None, 100, "SKIP"))
        self.assertEqual(result["services"]["seo"], scored(100, 100, 100, "REACH_OUT"))
        self.assertEqual((result["recommendation"], result["lead_service_id"], result["lead_service_name"]), ("REACH_OUT", "seo", "Search"))
        # The marketing answers change, and the other service stays as it was.
        for marketing in ({"marketing-budget": "YES", "active": "NO"}, {"active": "YES"}, {}):
            again = scoring.score(criteria, {"technology-budget": "YES", "fast": "NO", **marketing}, services, {})
            self.assertEqual(again["services"]["seo"], result["services"]["seo"], marketing)

    def test_a_good_answer_means_little_need(self):
        # Questions are worded so that yes or a high value is good. The engine turns that into need.
        self.assertEqual(self.score({"a1": "YES", "a2": "YES"})["need_score"], 0)
        self.assertEqual(self.score({"a1": "NO", "a2": "NO"})["need_score"], 100)
        rated = [criterion("r", "RATING", service="web")]
        self.assertEqual([self.score({"r": value}, criteria=rated)["need_score"] for value in ("5", "4", "0")], [0, 20, 100])
        # Fit is not turned around: a good answer raises it.
        self.assertEqual(self.score({"f1": "YES", "a1": "NO"})["fit_score"], 100)

    def test_a_service_not_offered_is_scored_and_is_never_the_lead(self):
        services = [service("web", offered=0), service("seo")]
        result = self.score({"a1": "NO", "b1": "YES", "f1": "YES"}, services=services)
        self.assertEqual(result["services"]["web"], scored(100, 100, 64, "REACH_OUT"))
        self.assertEqual((result["lead_service_id"], result["recommendation"], result["need_score"], result["confidence"]), ("seo", "SKIP", 0, 63))
        only = self.score({"a1": "NO", "f1": "YES"}, services=services)  # nothing that is offered has a score
        self.assertEqual((only["lead_service_id"], only["recommendation"], only["fit_score"], list(only["services"])), (None, None, None, ["web"]))

    def test_confidence_is_answered_weight_over_the_weight_of_the_service(self):
        # One answer puts all of that service's questions in play, the general ones too, and only that service's.
        self.assertEqual(self.score({"f1": "YES", "a1": "YES"})["services"]["web"]["confidence"], 64)  # (3 + 4) of (6 + 5)
        self.assertEqual(self.score({"f1": "YES", "a1": "YES", "a2": "NO"})["services"]["web"]["confidence"], 73)  # (3 + 5) of (6 + 5)
        both = self.score({"f1": "YES", "a1": "YES", "b1": "NO"})["services"]
        self.assertEqual((both["web"]["confidence"], both["seo"]["confidence"]), (64, 63))  # seo: (3 + 2) of (6 + 2)
        everything = {"f1": "YES", "f2": "YES", "f3": "5", "a1": "YES", "a2": "YES", "b1": "YES"}
        self.assertEqual({own["confidence"] for own in self.score(everything)["services"].values()}, {100})

    def test_retired_criteria_and_services_are_ignored(self):
        criteria = [*self.criteria, criterion("old", weight=10, active=0), criterion("gone", weight=10, service="dead")]
        services = [*self.services, service("dead", active=0)]
        answers = {"f1": "YES", "a1": "NO", "old": "NO", "gone": "YES"}
        self.assertEqual(self.score(answers, criteria=criteria, services=services), self.score({"f1": "YES", "a1": "NO"}))

    def test_a_value_that_no_longer_suits_counts_as_unknown(self):
        self.assertEqual(self.score({"f1": "YES", "f3": "YES", "a1": "NO"}), self.score({"f1": "YES", "a1": "NO"}))
        self.assertEqual(self.score({"a1": "MAYBE"})["services"], {})  # and scores no service

    def test_recommendation(self):
        high = {"f1": "YES", "f2": "YES", "f3": "5", "a1": "NO", "a2": "NO", "b1": "NO"}  # a good fit with every need
        self.assertEqual(self.score(high)["recommendation"], "REACH_OUT")
        self.assertEqual(self.score({"f1": "YES", "a1": "NO"})["recommendation"], "REACH_OUT")  # confidence 64
        self.assertEqual(self.score({"f2": "YES", "a2": "NO"})["recommendation"], "MAYBE")  # confidence 18 is too low
        self.assertEqual(self.score({"f1": "NO", "a1": "NO"})["recommendation"], "SKIP")
        self.assertEqual(self.score({"f1": "YES", "a1": "YES"})["recommendation"], "SKIP")  # a good fit with no need
        self.assertEqual(self.score({"a1": "NO"})["recommendation"], "MAYBE")  # Fit is unknown, not low
        self.assertEqual(self.score({"f3": "2", "a1": "NO"})["recommendation"], "MAYBE")  # Fit 40

    def test_thresholds_come_from_the_settings(self):
        answers = {"f3": "2", "a1": "NO"}  # Fit 40, Need 100, confidence 55
        self.assertEqual(self.score(answers, thresholds={"score.reach_out.min_fit": 40})["recommendation"], "REACH_OUT")
        self.assertEqual(self.score(answers, thresholds={"score.skip.max_fit": 41})["recommendation"], "SKIP")
        strict = {"score.reach_out.min_fit": 40, "score.min_confidence": 56}
        self.assertEqual(self.score(answers, thresholds=strict)["recommendation"], "MAYBE")

    def test_halves_round_up(self):
        need = criterion("n", service="web")
        criteria = [criterion("x", "RATING", weight=1), criterion("y", weight=7), need]
        self.assertEqual(self.score({"x": "5", "y": "NO", "n": "NO"}, criteria=criteria)["fit_score"], 13)  # 12.5
        # 22.5, although 3 x 0.3 is a little under 0.9 in floating point.
        choice = criterion("c", "CHOICE", weight=3, config={"choices": [{"code": "A", "points": 0.3}]})
        self.assertEqual(self.score({"c": "A", "y": "NO", "n": "NO"}, criteria=[choice, criterion("y", weight=1), need])["fit_score"], 23)


class Lead(unittest.TestCase):
    """The lead service: the recommendation, then the lower of Fit and Need, then their sum, then the order of the services."""

    def lead(self, numbers: Mapping[str, tuple[str | None, str | None]], **order: int) -> str | None:
        """Each service with the rating that is its Fit and the rating that is its Need: 5 is a Fit of 100, and a Need of 0."""
        criteria: list[Row] = []
        answers: Row = {}
        for name, (fit, need) in numbers.items():
            criteria += [{**criterion(f"{name}-fit", "RATING"), "service_ids": [name]}, criterion(f"{name}-need", "RATING", service=name)]
            answers.update({key: value for key, value in ((f"{name}-fit", fit), (f"{name}-need", need)) if value is not None})
        services = [{**service(name), "sort_order": order.get(name, 0)} for name in numbers]
        return scoring.score(criteria, answers, services, {})["lead_service_id"]

    def test_the_best_recommendation_leads(self):
        self.assertEqual(self.lead({"a": ("3", "3"), "b": ("4", "0"), "c": ("5", "5")}), "b")  # a Maybe, a Reach out, a Skip
        self.assertEqual(self.lead({"a": ("5", "5"), "b": ("3", "3")}), "b")  # a Maybe before a Skip, whatever the numbers

    def test_then_the_lower_of_fit_and_need_then_their_sum(self):
        self.assertEqual(self.lead({"a": ("5", "2"), "b": ("4", "1")}), "b")  # both Reach out: 100 and 60, against 80 and 80
        self.assertEqual(self.lead({"a": ("3", "2"), "b": ("3", "0")}), "b")  # the lower is 60 in both: 120 in all, against 160
        self.assertEqual(self.lead({"a": ("3", "3"), "b": ("2", "1")}), "b")  # both Maybe, the lower is 40 in both: 100 against 120
        self.assertEqual(self.lead({"a": (None, "0"), "b": ("2", "3")}), "b")  # a missing number counts as -1

    def test_then_the_order_of_the_services_and_a_skip_still_leads(self):
        same = {"b": ("3", "3"), "a": ("3", "3")}
        self.assertEqual(self.lead(same, a=2, b=1), "b")
        self.assertEqual(self.lead(same), "a")  # the same place: by id, so that it never depends on the order of a read
        self.assertEqual(self.lead({"a": ("0", "5"), "b": ("1", "5")}), "b")  # every service a Skip: the one that came closest
        self.assertIsNone(self.lead({"a": (None, None)}))


class Notable(unittest.TestCase):
    def test_when_a_change_belongs_on_the_timeline(self):
        base: Row = {"fit_score": 50, "need_score": 50, "recommendation": "MAYBE"}
        cases: list[tuple[Row, bool]] = [
            ({}, False),
            ({"fit_score": 54}, False),
            ({"fit_score": 55}, True),
            ({"need_score": 45}, True),
            ({"need_score": 46}, False),
            ({"recommendation": "SKIP"}, True),
            ({"fit_score": None}, True),
            ({"lead_service_id": "seo"}, True),
        ]
        for change, expected in cases:
            self.assertEqual(scoring.notable(base, {**base, **change}), expected, repr(change))
        empty: Row = {"fit_score": None, "need_score": None, "recommendation": None}
        self.assertFalse(scoring.notable(empty, empty))
        self.assertTrue(scoring.notable(empty, base))


class QuestionsInUseTest(unittest.TestCase):
    def test_a_service_that_is_not_active_has_none_of_its_questions_asked(self):
        criteria = [criterion("fit"), criterion("seo-1", service="seo"), criterion("old-1", service="old"), criterion("off", active=0)]
        services = [service("seo"), service("old", active=0)]
        self.assertEqual([c["id"] for c in scoring.in_use(criteria, services)], ["fit", "seo-1"])

    def test_a_service_that_is_only_not_offered_keeps_its_questions(self):
        criteria = [criterion("hosting-1", service="hosting")]
        self.assertEqual(len(scoring.in_use(criteria, [service("hosting", offered=0)])), 1)


if __name__ == "__main__":
    unittest.main()


class QuestionServices(unittest.TestCase):
    """specs/109-question-services/spec.md."""

    def shared(self, scored: int = 1) -> Row:
        return {**criterion("n2", weight=1), "section": "NEED", "service_ids": ["s1", "s2"], "scored": scored}

    def test_a_shared_question_counts_fully_in_each_of_its_services(self):
        criteria = [criterion("n1", service="s1"), self.shared()]
        found = scoring.score(criteria, {"n1": "YES", "n2": "NO"}, [service("s1"), service("s2")], {})
        self.assertEqual(found["services"], {"s1": scored(None, 50, 100, "MAYBE"), "s2": scored(None, 100, 100, "MAYBE")})
        self.assertEqual(found["need_score"], 100)

    def test_a_question_kept_out_of_the_score_counts_nowhere(self):
        criteria = [criterion("n1", service="s1"), self.shared(scored=0), {**criterion("f1"), "scored": 0}]
        found = scoring.score(criteria, {"n1": "YES", "n2": "NO", "f1": "NO"}, [service("s1"), service("s2")], {})
        self.assertEqual((found["services"], found["fit_score"], found["confidence"]), ({"s1": scored(None, 0, 100, "SKIP")}, None, 100))

    def test_a_question_about_retired_services_alone_is_in_no_score(self):
        retired, need = {**criterion("f2"), "service_ids": ["s2"]}, criterion("n1", service="s1")
        found = scoring.score([criterion("f1"), retired, need], {"f1": "YES", "n1": "NO"}, [service("s1"), service("s2", active=0)], {})
        self.assertEqual((found["fit_score"], found["confidence"]), (100, 100))  # the question that is not asked does not lower confidence
        found = scoring.score([criterion("f1"), retired, need], {"f1": "YES", "f2": "NO", "n1": "NO"}, [service("s1"), service("s2", active=0)], {})
        self.assertEqual((found["fit_score"], list(found["services"])), (100, ["s1"]))  # and an old answer to it counts no more

    def test_a_question_is_asked_while_one_of_its_services_is_active(self):
        general, stray = criterion("f1"), {**criterion("n9"), "section": "NEED"}
        criteria = [general, self.shared(scored=0), criterion("n1", service="s2"), stray, {**criterion("f2"), "service_ids": ["s2"]}]
        asked = [row["id"] for row in scoring.in_use(criteria, [service("s1"), service("s2", active=0)])]
        self.assertEqual(asked, ["f1", "n2"])  # not the FIT question of the retired service, not the question of the retired service alone, and not the NEED question with no service
