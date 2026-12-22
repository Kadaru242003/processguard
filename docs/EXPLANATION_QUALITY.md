# Why most model explanations are not shown whole (Dec 22, 2026)

Source: the 67 explanations DeepSeek and Qwen wrote in the recorded development runs (`evals/m4/results/dev_hf_*.json`), checked again
with today's verifier (`tools/redteam/recorded_sections.py`). No model was called. The explanations were written under older prompts, so
**these are not acceptance rates of the live system.**

- 1 of 67 passes whole. 54 of 67 keep at least one model-written section. 96 of 281 sections are kept (95 before the version after `32042b2`).
- Over all 216 recorded explanations: 1 passes whole, 276 of 914 sections are kept. For DeepSeek alone: 0 of 119 whole, 172 of 564 sections. This counts sections and is no accuracy of explanations.
- The decision, the table and every number come from code either way. What is lost is prose.

| Rule that refused | Explanations hit (only reason) | Is the refusal right? | Could code repair it? |
|---|---|---|---|
| V5 ranks something nobody asked to rank | 62 (13) | Right by today's rule. The sentences are mostly true, and were allowed when they were written | No. Since then the model is no longer sent ranking rows outside the goal, which should reduce it; not measured |
| V2 `{{OUTCOME}}` inside a longer sentence | 49 (4) | Too strict in style, not in substance | Yes: split the sentence. Not done, because the second half would then need its own check and the fixed text already states the outcome |
| V6 pass or fail statement without its evidence | 16 (0) | Right: it cites no constraint result | No. Attaching a citation for the model would be inventing evidence |
| V4 a claimed sensitivity that differs from the computed one | 13 (0) | Right | No |
| V2 unknown placeholder | 6 (0) | Right | Not worth it |
| V5 contradicts the computed order | 4 (0) | Mixed: a tie called "first" is wrong; "form the front" (Pareto) is ambiguous | No |
| V2 a value beside the wrong scenario or quantity | 3 (0) | Mostly right; one is a list the reader of the rule cannot follow | No |
| V8, V6, V7, V10 (free digits, false superlative, missing outcome, mixed configurations) | 1 to 2 each | Right | No |

**Decision: no rule was changed.** The largest group is a scope rule working as designed, and the false statements caught in the other
groups are the reason the verifier exists. Loosening it would trade a safety property for longer prose.

**Is the fallback visible?** Yes. Each section says whether the model or fixed text wrote it, and the execution trace shows the rejection.
