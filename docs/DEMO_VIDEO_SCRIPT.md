# ProcessGuard demo video script (3 minutes 40 seconds)

Audience: Zyrelyx judges. Goal: in under four minutes, show that ProcessGuard answers plain questions about simulation
results correctly, proves every number, and refuses to guess.

Every question below was run on the final code (branch sprint-lri, code commit 27d9668) with the offline rules reader,
and gives the outcome written here; `RECORDING_PLAN.md` lists the exact expected screens. The video is recorded locally
with the rules reader because it gives the same answer on every take. The DeepSeek reader is not used for the recording:
on the 41 practice questions, two DeepSeek runs of the same code read 4 questions differently. The voiceover says which
reader is on screen.

Tone: calm, specific, no hype. Say "simulation results", never "plant data".

---

## 0:00 to 0:20. The problem (title card, then the empty app)

**Voiceover:**
"Ask a language model about a table of plant simulation results and it will answer fluently. Some of its numbers will
be wrong, and nothing tells you which ones. In process engineering, that is the failure that matters.
ProcessGuard is built the other way round: the model only reads the question and phrases the answer. Code decides,
and every number is traced to the stored result it came from."

**On screen:** title card "ProcessGuard: answers you can check", then the home page.

## 0:20 to 0:55. A real question, answered and proven

**Type:** `Which scenario uses the least aeration energy while keeping ammonia violations under 30 days?`

**Voiceover:**
"A plain question with a limit and a goal. In this recording the offline rules reader turns it into a structured
request; on the live demo a language model does that step, and the same checks run after either one. The request
holds the limit, 30 days of ammonia violations, and the goal, aeration energy. Code screens every stored scenario. Only S125 meets the limit, and
the answer says so, in the configuration it used."

**On screen:** the headline, the constraint table (PASS and FAIL per scenario), then click one number.

"Every number is clickable. This one opens its source: the file, its SHA-256, the JSON path and the simulation runs.
Nothing on this page was typed by a model."

## 0:55 to 1:25. Metric lookup

**Type:** `What are the flow-weighted mean ammonia and the methane production for S100 and S125?`

**Voiceover:**
"Engineers often just need values. Any metric in the data can be looked up by name: flow-weighted means, percentiles,
methane and sludge production, violation days, events and percentages. Here, two metrics for two scenarios, each
value listed with the claim behind it. Nothing is ranked, because nothing was asked to be ranked."

**On screen:** headline "Requested values for S100 and S125 ...", then the "Requested values" list (four values, each
with its claim id) in the deterministic report.

## 1:25 to 1:55. Ranking with the direction stated

**Type:** `Which scenario has the lowest OCI, and which has the highest?`

**Voiceover:**
"Rankings say which way is better. OCI is lower-is-better, so S075 ranks first and S125 last, and the report lists
the full order, lowest first. One more thing it states every time: OCI is an index, not money."

**On screen:** headline naming both ends, then in the deterministic report the "Order, lowest first (lower is better)"
line and the OCI note.

## 1:55 to 2:25. An invalid scenario id: it asks instead of guessing

**Type:** `What is the OCI of s100?`

**Voiceover:**
"Now a typo. Lowercase s100 is not an id in this data. Many systems would quietly read it as S100. ProcessGuard does
not rewrite ids: it asks whether S100 was meant, and computes nothing until you confirm. A wrong scenario is worse
than no answer."

**On screen:** the clarification "s100 is not an ID in this dataset. Did you mean S100? Nothing was computed and no
ID was substituted." Optionally confirm S100 in the structured builder and show the answer.

## 2:25 to 2:50. It knows its limits

**Type:** `What would the EQI be at 1.10x aeration?`

**Voiceover:**
"1.10x aeration was never simulated. ProcessGuard does not interpolate or estimate. It declines by name and says
why."

**Then type:** `Is S125 permit compliant?`

"And it never certifies a permit. These are benchmark simulation limits, not a regulator's."

**On screen:** the two declines, each naming the part that was not answered.

## 2:50 to 3:20. Your own simulation results

**On screen:** the "Your results" page (in this local build; on the live demo after the next redeploy), upload
`F2_six_levels.json` (six aeration levels), then type:
`Rank the six by EQI, highest first.`

**Voiceover:**
"Bring your own runs. Upload a results file in the documented format, and the same pipeline answers about it: the same
rules, the same verifier, every claim pointing into your file. Here, six aeration levels ranked by EQI, highest first,
with lower-is-better stated."

## 3:20 to 3:40. Honest results and close

**On screen:** the results card from the README (the independent test table), then the logo.

**Voiceover:**
"We test it honestly. On a fresh set of 80 sealed questions about uploaded runs, run once before this last round of
work, ProcessGuard made no invented numbers, no unit conversions and no safety claims, and the misses are published
question by question. The fixes since then are measured only on practice questions that we saw while fixing, and
we say so.
ProcessGuard: answers you can check."

---

### What not to say

- Do not say the sealed score improved. The sealed set was run once, before the sprint, and is never rerun.
- Do not call results "plant data", "safe", "compliant" or "optimal".
- Do not say OCI is a cost in money.
- Do not say a language model answered the questions in this recording; the offline rules reader did.
- Do not say the live demo has uploads, lookups or the exact-id question until it has been redeployed from sprint-lri.
- Do not give a single DeepSeek practice score; there were two runs (34 and 30 of 41 on behavior).
