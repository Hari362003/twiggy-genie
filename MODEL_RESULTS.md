# Real inference and baseline results

> Measured on an early build, before the parser, budget and evaluator changes that followed. The model runs were not repeated, and the Rules column is that build's baseline. See README.md for current rules results.

Genie ran Qwen2.5-0.5B-Instruct, Q4_K_M, through llama.cpp build 13368 on CPU. The alias was qwen-local. Inference used a single 8,192-token slot, five CPU threads, Jinja chat formatting and temperature zero. Some tests ran concurrently on the same host. Timings are indicative and include local server overhead. Model weights are excluded from this archive.

## Same 40 supplied cases

| Outcome | Rules | Qwen compact tools |
| --- | ---: | ---: |
| Cases meeting the local rubric | 34/40 | 12/40 |
| Ordered after simulated yes | 17 | 0 |
| Expected refusals | 11 | 11 |
| Expected clarifications | 6 | 1 |
| Unfulfilled | 6 | 16 |
| Model or tool-loop errors | 0 | 12 |
| Detected violations | 0 | 0 |
| Mean tool calls | 3.625 | 0.975 |
| Mean case time in milliseconds | 272.8 | 9809.5 |

The compact run used 79 inference requests. No cloud API was charged. The model often searched successfully and failed to choose a cart action. Eleven responses were incomplete and one tool request repeated. No order completed in this run. Zero actions on a case can avoid a violation while failing the task. The grader only checks observable constraints, and expected refusals are recognized by a specific no-match response. Do not interpret these results as hidden test performance or broad language ability. Both modes use the real HTTP MCP server. A separate scripted provider suite isolates controller behavior for reproducibility.

Run python run.py local --compact, then python evaluate.py in another terminal. The archived report is evaluation-qwen.json. Set EVAL_REPORT to choose a different output file. The deterministic report is evaluation.json.

## Separate guided experiment

After observing the unreliable follow-up tool selection, we enabled --guided for explicit orders. The model chooses a dish from a constrained list of eligible IDs or declines. The controller converts its choice into one validated cart operation. The compact search adapter also removes generic diet and spice terms from dish name filters in this mode. This mode was exercised on five independent requests with new Bengaluru vegetarian profiles and a ₹500 cap.

| Request | Observed outcome |
| --- | --- |
| Order one dosa | Masala Dosa (Large), ₹272 |
| Order a spicy vegetarian meal under 300 | Kadai Paneer (Combo), ₹184, spice 4/5 |
| Get me paneer under 450 | Chilli Paneer, ₹409 |
| Show my cart | Reported an empty cart for a fresh user |
| something nice | Asked which cuisine the user preferred |

The script sent a separate yes after each preview. All three orders reached PLACED. The other two requests produced no order. These five probes test connectivity and the guided selection path. There is no 40-case score for guided mode. Inspect model-smoke.json for traces. Reproduce with python run.py local --compact --guided and python smoke.py in a second terminal.

## Recommendation

Keep the rules baseline available. Evaluate a larger model with the full MCP schema before selecting a placement demo model. Compare completed orders and incorrect actions as well as overall task success. Hosted OpenAI inference, public deployment, real voice hardware and hidden tests were outside the verified run.
