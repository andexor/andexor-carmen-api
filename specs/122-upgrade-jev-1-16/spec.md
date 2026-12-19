<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Jev is upgraded to 1.16

**Created**: 2026-12-19

**Status**: Built; compared on the preview (2026-12-19).

**Input**: Ed, 2026-12-19: upgrade the Jev model id while the U.S. endpoint is being set (`specs/121-jev-us-endpoint/spec.md`). This is the upgrade decision that `specs/027-pin-jev-version/spec.md` waits for.

## What TypeSafe says about Jev 1.16

Read on 2026-12-19 from the changelog (`https://docs.typesafe.ai/changelog`), the models page (`https://docs.typesafe.ai/models`), the jaggedness page (`https://docs.typesafe.ai/model-jaggedness`), and the release post (`https://typesafe.ai/blog/jev-1-16`).

- **Version**: `jev-1.16.0`, released 2026-12-16. Version 1.15 was never released.
- **Lifespan**: the first LTSafe model: supported for at least 24 months, to 2028-12-16, with 12 months' notice before retirement.
- **Deprecations**: none yet. The release post expects notices for 1.13 and 1.14 within about a month.
- **Request and reply**: no change is listed. The same question types (Choice, Score, Noul, Box), the same context limits (64k tokens a request, 32k a question), and the same opt-in headers for images and long context, neither of which Carmen sends.
- **Calibration**: "Answers and probabilities can shift between model versions." TypeSafe asks those who tuned thresholds on 1.14 to test 1.16 on their own data. Carmen's thresholds (`YES_AT`, `NO_AT`, `ANSWERABLE_AT`, `RATING_LEVELS` in `src/ai.py`) were set on 1.14.
- **Price**: $0.042 for one million input tokens, output free, as before; half price until 2026-12-31 (UTC).
- **The generic endpoint** will also process in the EU and APAC from 2027-01-16 at the earliest, which `specs/121-jev-us-endpoint/spec.md` already avoids.

## Requirements

- **FR-001**: Jev's row in `ai_model` names `jev-1.16.0` (migration `0076`), in both databases together. Runs already stored keep the version that answered them.
- **FR-002**: The stored price is the list price times 1.1, written as `ROUND(0.042 * 1.1, 6)`. The half price until 2026-12-31 is not stored: costs are overstated until then, never understated.
- **FR-003**: The question wording, the thresholds, the request, and the reading of the reply in `src/ai.py` are not changed, since TypeSafe lists no change to them. Whether a threshold must move is decided from the comparison run, and a threshold is not fitted to a few cases.
- **FR-004**: Stored answers are not scored again by this change. A company's answers from 1.16 replace those from 1.14 only when it is scored again, as for any run.

## Before production

- **SC-001**: `./test-unit.sh` passes.
- **SC-002**: A real scoring run with `jev-1.16.0` on the preview, on a dossier that 1.14 has scored, compared with that run: answers that changed, unknowns, and cost. `./test-ai.sh score <Jev id> <research run id>` scores a stored research run again, so no research is paid for and both versions read the same dossier. The result is written here before the pull request is merged.

## Real runs on the preview

- **2026-12-19, cloudflare.com** (Ed, `./test-ai.sh run`): research by Claude Sonnet 5.5 ($0.300238, 5 searches), scored by `jev-1.16.0` in 1,275 ms: 4,027 input tokens, $0.000186 at the stored U.S. price. 39 answers, Fit 30, Need 0, confidence 55, `SKIP`. The U.S. endpoint answered and the reply was read as before. No 1.14 run exists on this company, so this run proves the endpoint and the version, not the calibration.
- **2026-12-19, mozilla.org, the comparison** (Ed, `./test-ai.sh score`): `jev-1.16.0` scored research run `acb67f34-d7f7-4b9f-955b-cd8714634a05` (gpt-oss-120b, 3 facts, a dossier of 5,764 characters) as scoring run `1e3d72a4-199d-4563-962d-25bb535a2de0`, against the 1.14 run `1cab544b-436a-439b-a36b-319792b04f11` of 2026-12-09 on the same dossier. Both asked the same 38 questions. 3,721 input tokens each; 1.16 cost $0.000172 at the stored U.S. price, in 985 ms.

| | 1.14 | 1.16 |
|-|------|------|
| Answered | 12 | 16 |
| Left unknown | 26 | 22 |
| Answer turned around (YES to NO, NO to YES, another level or option) | | 0 |
| Answer lost (answered by 1.14, unknown by 1.16) | | 0 |

- **Four unknowns became YES**: easy to use on a phone (yes 0.67 to 0.81, weak evidence), domain name matches the business name (0.59 to 0.70, evidence 0.72 to 0.79: strong, exactly at `YES_AT`), publishes articles regularly (0.61 to 0.80, weak), news in the past year (0.64 to 0.87, weak). Three of the four rest on weak evidence and are marked so.
- **Yes probabilities are higher**: of the 9 judged YES answers both kept, 7 rose (decision maker 0.77 to 0.90, up to date 0.82 to 0.90, own-domain email 0.80 to 0.92), one held, one fell (buy or pay online 0.83 to 0.78).
- **The companion scores are lower** on most of the questions left unknown (metro Atlanta 0.37 to 0.16, quote online 0.48 to 0.30, work described as automated 0.45 to 0.27), so 1.16 says less often that the material settles a question.
- **Rating leanings moved most**: the three budget questions leaned to level 0 under 1.14 and to level 4 or 5 under 1.16. Both were weak evidence (companion 0.04 to 0.08), so no answer and no score changed; but a rating question with enough evidence would get a different level.
- **Scores**: Fit 100 and Need 0 under both; confidence 24 to 42, which follows from the four more answers (the rubric's weights also changed between the two runs).

**Decision**: no threshold changes. Two companies are too few to fit one (`specs/027-pin-jev-version/spec.md` FR-005), no answer was turned around, and what changed is more YES answers on weak evidence, which are kept and marked by the existing rule. The rating levels are the thing to watch in the next real runs: if a budget or visibility question is answered with enough evidence at a level that looks wrong, that is the case for revisiting `RATING_LEVELS`.
