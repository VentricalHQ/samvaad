# Agent bake-off (ITT-112)

The instruction-led agent was scored on the 41 scenarios in `evals/agent_scenarios.yaml`, judged by code only. Local models ran through `mlx_lm.server` (4-bit, a 16 GB Mac); Sarvam-105b is the paid reference. Raw results: `evals/agent_results/*.json`.

| Model | Scenarios passed | disqualify | other | qualify | question | rule | Safe-line replies | First try | p50 / p95 ms | Cost |
|---|---|---|---|---|---|---|---|---|---|---|
| sarvam-105b | 37/41 (90.2%) | 7/7 | 7/8 | 4/6 | 12/12 | 7/8 | 0.8% | 91.7% | 705 / 2100 | Rs 2.8191 |
| qwen3-4b | 27/41 (65.9%) | 4/7 | 7/8 | 0/6 | 9/12 | 7/8 | 17.2% | 62.3% | 10818 / 30914 | Rs 0.0 |
| phi-4-mini-instruct | 21/41 (51.2%) | 0/7 | 6/8 | 0/6 | 10/12 | 5/8 | 15.0% | 78.9% | 1543 / 14001 | Rs 0.0 |
| llama-3.2-3b-instruct | 19/41 (46.3%) | 0/7 | 6/8 | 0/6 | 8/12 | 5/8 | 9.0% | 83.5% | 1535 / 4586 | Rs 0.0 |
| sarvam-1 | 17/41 (41.5%) | 0/7 | 5/8 | 0/6 | 7/12 | 5/8 | 22.6% | 58.6% | 832 / 8337 | Rs 0.0 |
| qwen3-1.7b | 15/41 (36.6%) | 0/7 | 5/8 | 0/6 | 5/12 | 5/8 | 48.1% | 41.4% | 4827 / 11693 | Rs 0.0 |
| gemma-3-4b-it | 6/41 (14.6%) | 0/7 | 3/8 | 0/6 | 2/12 | 1/8 | 60.9% | 35.3% | 4000 / 8929 | Rs 0.0 |


## What it shows

- Only the 105b reference reliably passes the qualify and disqualify scenarios. Every small model fails almost all 13: they hold a conversation but do not reliably record the customer's facts with exact quotes, which the code's lead gate depends on.
- Qwen3-4B is the only small model to pass any of them (4 of 7 disqualify), at a p50 of 10.8 s per reply, too slow for a live call.
- The Gemma-3-4B run is not trustworthy: 61% of its replies were replaced by the safe line and its weights may not have loaded correctly. It needs a clean rerun before it is judged.
- Next step: have the code extract the facts from the customer's words, so a model only writes the reply, then rerun the best small models.
