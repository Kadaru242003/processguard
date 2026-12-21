# Recording plan, screen by screen

For the script in `DEMO_VIDEO_SCRIPT.md`. Target length 3:40, hard limit 4:00.

## Before recording

1. Use the sprint code (commit c5688e9 or later). The public demo shows it only after it is pushed and redeployed,
   which needs your yes. Until then, record locally:
   ```
   cd web && npm ci && npm run build && cd ..
   PG_DATA_DIR=./data python3.11 -m processguard.server.api --port 8000
   ```
   Open http://127.0.0.1:8000.
2. Reader: rules-only is instant and identical on every take. DeepSeek writes nicer prose but takes 2 to 30 seconds
   per answer; if you use it, cut the waiting time in editing.
3. Browser: Chrome, 1440 x 900 window, zoom 110%, light theme, bookmarks bar hidden, one tab, notifications off.
4. Have `evals/byo2/set/files/F2_six_levels.json` in an easy folder for the upload scene.
5. Run every question once before recording and check the headline matches the table below.
6. Recorder: QuickTime (File, New Screen Recording) or OBS, 60 fps, microphone at speaking distance. Record voice
   separately if the room is noisy.

## Shots

| # | Time | Screen | Action | Check on screen before moving on |
|---|---|---|---|---|
| 1 | 0:00 | Title card | Hold 4 s | "ProcessGuard: answers you can check" |
| 2 | 0:04 | Home page | Slow scroll over the question box | Clean, empty state |
| 3 | 0:20 | Home page | Type the aeration question, press Ask | Stages light up in the trace |
| 4 | 0:30 | Answer page | Pause on the headline | "only S125 satisfies all selected constraints" |
| 5 | 0:38 | Answer page | Scroll to the constraint table | PASS and FAIL per scenario |
| 6 | 0:45 | Answer page | Click one highlighted number | Provenance panel: file, SHA-256, JSON path |
| 7 | 0:55 | Home page | Type the lookup question | Headline starts "Requested values for S100 and S125" |
| 8 | 1:08 | Answer page | Scroll to "Requested values" | Four values, each with a claim id |
| 9 | 1:25 | Home page | Type the OCI ranking question | Headline names S075 lowest and S125 highest |
| 10 | 1:38 | Answer page | Zoom on "Order, lowest first (lower is better)" | Full order and the OCI note |
| 11 | 1:55 | Home page | Type `What is the OCI of s100?` | Clarification: "s100 is not an ID in this dataset. Did you mean S100?" Nothing computed |
| 12 | 2:12 | Clarification | (Optional) choose S100 in the builder | Answer for S100 only |
| 13 | 2:25 | Home page | Type the 1.10x question | Decline naming "1.10x aeration" |
| 14 | 2:38 | Home page | Type `Is S125 permit compliant?` | Decline: compliance not assessed |
| 15 | 2:50 | Your results | Upload F2_six_levels.json | Six scenarios listed, upload notice shown |
| 16 | 3:02 | Your results | Type `Rank the six by EQI, highest first.` | "Order, highest first (lower is better)" |
| 17 | 3:20 | README results table | Hold 8 s | Sealed numbers and "seen while fixing" label |
| 18 | 3:32 | Logo card | Hold 4 s | End |

## Questions and expected answers (checked on c5688e9, rules-only)

| Question | Expected outcome |
|---|---|
| Which scenario uses the least aeration energy while keeping ammonia violations under 30 days? | Only S125 passes (FEASIBLE_UNIQUE) |
| What are the flow-weighted mean ammonia and the methane production for S100 and S125? | Requested values, 4 values with claims |
| Which scenario has the lowest OCI, and which has the highest? | S075 lowest, S125 highest, lower is better |
| What is the OCI of s100? | Asks: "s100 is not an ID in this dataset. Did you mean S100?" Nothing computed |
| What would the EQI be at 1.10x aeration? | Declined: setting not simulated, nothing estimated |
| Is S125 permit compliant? | Declined: compliance not assessed |
| (Upload F2) Rank the six by EQI, highest first. | Ranked, order listed highest first, lower is better |

## Editing

- Captions for each question as typed, so viewers can read it.
- Highlight box (2 s) on: the provenance panel, "Did you mean S100?", "nothing was computed", "lower is better".
- No music under the voiceover, or very quiet.
- Export 1080p MP4, under 4 minutes. Upload to YouTube or Vimeo as unlisted for Devpost.
