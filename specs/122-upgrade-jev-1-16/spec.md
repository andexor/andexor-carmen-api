<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: Jev is upgraded to 1.16

**Created**: 2026-12-19

**Status**: Built; the comparison run on the preview is still to be made.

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
- **To compare**: the preview's last 1.14 scoring run is `1cab544b-436a-439b-a36b-319792b04f11` (mozilla.org, 2026-12-09) on research run `acb67f34-d7f7-4b9f-955b-cd8714634a05`. The rubric has changed since, so the comparison is made question by question, for the questions both runs asked, not by the totals.
