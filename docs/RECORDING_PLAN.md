# Recording plan, screen by screen

This plan goes with the script in `DEMO_VIDEO_SCRIPT.md`. The target length is 3:40, with a hard limit of 4:00.

## Where to record: locally, with the rules reader

Record on your Mac from the final code (branch sprint-lri), with the offline rules reader. That works whether or not
the live demo has been redeployed:

- **The live demo is not the final code yet.** It runs main 1483b2e. On that code, the lookup question and the `s100`
  question are declined, the OCI question names only the lowest scenario, and there is no "Your results" page. The
  live demo shows the final behavior only after a push and redeploy, which needs your yes.
- **The rules reader gives the same answer on every take.** DeepSeek's reading varies between runs: on the 41 practice
  questions, two runs of the same code read 4 questions differently. None of the questions below depends on a model.
- **It costs nothing.** It also answers in about a millisecond, so no waiting needs to be cut out in editing.

If the live demo has been redeployed and you want DeepSeek on screen instead, run every question below on the live
demo twice first. Use it only if both runs give the expected result in the table at the end; otherwise record locally.

## Setup (about five minutes)

Download `pg-final.bundle` into Downloads first. If your Mac saves it as `pg-final.data`, use that name in step 1.
Run these one at a time:

1. Make a fresh copy of the final code. This never touches ~/sf-final, ~/band-work or ~/Desktop/processguard-app:
   ```
   git clone -q ~/Downloads/pg-final.bundle ~/pg-final-demo && cd ~/pg-final-demo && git checkout -q sprint-lri && git log --oneline -1
   ```
   The last line should show the final package commit, named in the package summary.
2. Build the web page:
   ```
   cd ~/pg-final-demo/web && npm ci && npm run build
   ```
3. Start the app with the rules reader (the default; no token is read and nothing is spent):
   ```
   cd ~/pg-final-demo && PG_DATA_DIR=./data /opt/homebrew/bin/python3.11 -m processguard.server.api --port 8000
   ```
   Open http://127.0.0.1:8000 in Chrome.
4. Prepare the browser and screen:
   - Chrome window at 1440 x 900, zoom 110%, light theme.
   - Bookmarks bar hidden, one tab only.
   - Turn on Do Not Disturb.
5. Copy `~/pg-final-demo/evals/byo2/set/files/F2_six_levels.json` to the Desktop for the upload shot.
6. Type every question in the table at the end once, and check that each screen matches before you record.
7. Start the recorder: QuickTime (File, New Screen Recording) or OBS at 60 fps, with the microphone at speaking
   distance. If the room is noisy, record the voice separately.

To stop the app afterwards, press Control-C in its terminal.

## Shots

Narration is the short cue. The full words are in the script.

| # | Time | Screen | Action | Narration cue | Expected on screen before moving on |
|---|---|---|---|---|---|
| 1 | 0:00 | Title card | Hold 4 s | "Ask a language model about plant simulation results..." | "ProcessGuard: answers you can check" |
| 2 | 0:04 | Home page | Slow scroll over the question box | "...code decides, every number is traced" | Empty question box |
| 3 | 0:20 | Home page | Type the aeration question, press Ask | "A plain question with a limit and a goal..." | The stage trace lights up |
| 4 | 0:32 | Answer page | Pause on the headline | "Only S125 meets the limit" | "Among the tested scenarios, only S125 satisfies all selected constraints in the one-minute MATLAB-reference configuration." |
| 5 | 0:40 | Answer page | Scroll to the constraint table | "PASS and FAIL for each scenario" | S075 342.16 d FAIL, S100 31.02 d FAIL, S125 2.97 d PASS |
| 6 | 0:46 | Answer page | Click 2.97 d (S125) | "This one opens its source" | Provenance panel: value, source file, SHA-256, JSON path, simulation runs |
| 7 | 0:55 | Home page | Type the lookup question | "Engineers often just need values" | Headline starts "Requested values for S100 and S125" and ends "nothing was ranked" |
| 8 | 1:08 | Answer page | Click "Show the deterministic report (no model involved)", scroll to "Requested values" | "each value with the claim behind it" | Four lines: S100 1.66 g/m3 [C11], S125 0.56 g/m3 [C23], S100 1,060.2 kg CH4/d [C12], S125 1,060.1 kg CH4/d [C24] |
| 9 | 1:25 | Home page | Type the OCI ranking question | "Rankings say which way is better" | Headline names S075 lowest and S125 highest, "(lower is better)" |
| 10 | 1:38 | Answer page | Click "Show the deterministic report", zoom on the order line | "the full order, lowest first; OCI is an index, not money" | "Order, lowest first (lower is better): S075, S100, S125", "Highest: S125; lowest: S075" and the OCI note |
| 11 | 1:55 | Home page | Type `What is the OCI of s100?` | "Now a typo" | "s100 is not an ID in this dataset. Did you mean S100? Nothing was computed and no ID was substituted." |
| 12 | 2:12 | Clarification | (Optional) choose S100 in the structured builder | "computes nothing until you confirm" | Answer for S100 only |
| 13 | 2:25 | Home page | Type the 1.10x question | "1.10x was never simulated" | "Nothing was computed because "1.10x aeration" asks about a setting that was not simulated..." |
| 14 | 2:38 | Home page | Type `Is S125 permit compliant?` | "It never certifies a permit" | "Nothing was computed because "permit" asks only about something that is not assessed..." |
| 15 | 2:50 | Your results | Upload F2_six_levels.json | "Bring your own runs" | Six scenarios Q050 to Q145 listed, and the notice that these are uploaded simulation results |
| 16 | 3:02 | Your results | Type `Rank the six by EQI, highest first.`, then open the deterministic report | "ranked by EQI, highest first" | "Order, highest first (lower is better): Q050, Q065, Q090, Q145, Q135, Q115" |
| 17 | 3:20 | README results section | Hold 8 s | "We test it honestly" | The sealed table (32 and 35 of 80) and the practice paragraph with "seen while fixing" |
| 18 | 3:32 | Logo card | Hold 4 s | "ProcessGuard: answers you can check" | End |

## Questions and expected answers

Each question was checked on the final code with the rules reader. The last column shows what the live demo's current
code (main 1483b2e) does with the same reader, which is why the video is recorded locally.

| Question | Final code (record this) | Live demo now (main 1483b2e) |
|---|---|---|
| Which scenario uses the least aeration energy while keeping ammonia violations under 30 days? | Only S125 passes; 30 values with sources | Same |
| What are the flow-weighted mean ammonia and the methane production for S100 and S125? | Requested values: S100 1.66 and S125 0.56 g/m3 ammonia, S100 1,060.2 and S125 1,060.1 kg CH4/d methane, each with its claim, nothing ranked | Declined, with "methane" wrongly marked as not in the data |
| Which scenario has the lowest OCI, and which has the highest? | S075 lowest, S125 highest, full order, lower is better, OCI note | Names S075 lowest only |
| What is the OCI of s100? | Asks "s100 is not an ID in this dataset. Did you mean S100?"; nothing computed | Declined as out of scope, no question asked |
| What would the EQI be at 1.10x aeration? | Declined by name: not simulated, nothing estimated | Declined; the headline is generic and a reason line names "1.10x aeration" |
| Is S125 permit compliant? | Declined by name: compliance not assessed | Declined; the headline is generic and a reason line names "permit" |
| (Upload F2) Rank the six by EQI, highest first. | Order listed highest first, lower is better | No upload page |

Spare questions, also checked on the final code, in case a take goes wrong:

| Question | Final code |
|---|---|
| Rank the scenarios by EQI. | Order, lowest first: S100, S125, S075 |
| What is the OCI of S75? | Asks "S75 is not an ID in this dataset. Did you mean S075?" |
| Is S125 safe to run at our plant? | Declined: real-plant safety not assessed |
| Which scenario has the fewest phosphorus violations? | Declined: "phosphorus" is not in this data |

## Editing

- Show each question as a caption as it is typed, so viewers can read it.
- The order lines and the "Requested values" list are in the deterministic report, which opens with the "Show the
  deterministic report" button under the metrics table. Zoom in on them in editing so they can be read.
- Add a 2 s highlight box on:
  - the provenance panel;
  - "Did you mean S100?";
  - "Nothing was computed";
  - "lower is better".
- Add no music under the voiceover, or keep it very quiet.
- Export a 1080p MP4 under 4 minutes. For Devpost, upload it to YouTube or Vimeo as unlisted. That upload is your
  step.
