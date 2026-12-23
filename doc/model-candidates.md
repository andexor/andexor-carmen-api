# Carmen Model Candidates

New AI models Carmen could use for research and scoring. Checked 2026-11-30 against Cloudflare and Anthropic documentation. No model was run, so quality is untested. Prices are US dollars per million tokens, input / output.

> **No manual steps are needed for any model below.** They run on the Workers AI binding or the Claude API key that Carmen already has. You need no new account, key, credit purchase or secret.

## Scoring: Cloudflare decision models

These are the most interesting find. Clef takes the same three question types as Jev (`noul`, `choice`, `score`) and returns probabilities in a matching shape. Carmen's question builder and answer rules for Jev should carry over. They score only and cannot research.

| Model | Price | Context | Why consider it |
| --- | --- | --- | --- |
| `@cf/cloudflare/clef` | $0.24 / free | 65,536 | First choice. A second decision model to compare with Jev, hosted by Cloudflare with zero data retention. |
| `@cf/cloudflare/clef-flash` | $0.038 / free | 24,576 | Very cheap. The small context is the risk with a long dossier. |

Two limits must be handled in code:

- **Silent truncation.** Clef cuts long text to fit, and its documented reply has no field that says so. Carmen must check the size first and fail the run if the material is too long. Otherwise a score could rest on half a dossier.
- **64 questions per request.** Carmen sends two per criterion. The rubric has at most 22 criteria that go to a model, so at most 44 questions. From 33 criteria the request must be split.

The thresholds in Carmen (yes at 0.7, no at 0.3, answerable at 0.7) were set for Jev. Compare Clef with Jev on the same dossiers before trusting them.

## Research and scoring: open models on Workers AI

These fit the current Workers AI adapter. Like the open models Carmen has now, they cannot search the web: they read pages that Carmen fetches from the company's website. All are hosted by Cloudflare with zero data retention.

| Model | Price | Context | Assessment |
| --- | --- | --- | --- |
| `@cf/deepseek-ai/deepseek-v4.1-flash-1017` | $0.30 / $1.20 | 1,048,576 | Strongest candidate. Far cheaper than GLM-5.3 ($1.40 / $4.40). Needs Workers Paid, which GLM-5.3 already requires. |
| `@cf/google/gemma-4-26b-a4b-it` | $0.10 / $0.30 | 256,000 | Low cost. A good replacement to test for Llama 3.3 70B, which answered no criterion in Carmen's earlier test. |
| `@cf/zai-org/glm-4.7-flash` | $0.06 / $0.40 | 131,072 | Cheapest input. Another low-cost option. Its published schema differs from the others, so test the request shape first. |
| `@cf/qwen/qwen3.8-27b` | $0.45 / $3.20 | 262,144 | Usable, with a lower priority. Output is costly and its default reasoning level is the highest one, `xhigh`. |

Reasoning counts as output tokens, so the real cost per run can differ a lot from what the prices suggest. Carmen's adapter relies on JSON schema output. Their schemas accept it, except that I could not confirm the request shape for GLM-4.7-Flash. Only a real run shows whether each one follows the schema.

`gpt-oss-120b` and `GLM-5.3` from your list are already in Carmen.

## Claude models, called directly

Use Carmen's existing Claude adapter and key, not the Cloudflare listing. That keeps web search working and adds no second bill. Claude Sonnet 5.6 is already in Carmen.

| Model | Price | Context | Assessment |
| --- | --- | --- | --- |
| `claude-haiku-5-5` | $0.10 / $0.50 | 1,000,000 | Strong candidate for research and scoring. It supports web search with dynamic filtering. Above 100,000 prompt tokens the price is $0.50 / $2.50. Search still costs $10 per 1,000 searches, so research savings are smaller than the token price suggests. |
| `claude-opus-5-5` | $4.00 / $20.00 | 1,000,000 | Optional, as a quality reference for comparisons. Twice the token price of Sonnet 5.6. |

## Suggested order

1. Claude Haiku 5.5: a model row only, if a real run confirms the current request works.
2. DeepSeek V4.1 Flash and Gemma 4: a model row and a context size entry each.
3. Clef: new adapter code that reuses the Jev logic, the size check, and a comparison with Jev.
4. GLM-4.7-Flash, Qwen 3.8, Clef-flash and Opus 5.5: add if the first results leave a gap.

Each model needs an `ai_model` row added by a migration, so that pull request waits for your review. Real test runs on the preview cost money and are run on demand.

## Sources

[Workers AI model pages](https://developers.cloudflare.com/workers-ai/models/), [Cloudflare decision models](https://developers.cloudflare.com/workers-ai/concepts/decision-models/), [Claude Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [Claude web search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool).
