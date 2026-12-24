---
title: ProcessGuard
emoji: 🛡️
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Verified answers on simulated wastewater aeration
---

# ProcessGuard (live demo)

Research prototype. Simulation only. Not for operating a real plant.

**This public demo runs on fixed rules only (Provider: mock, model `grammar-template-v1`). No AI model is called.** The code can also use a language
model to read the question and word the explanation where one is switched on; the same code then still validates, computes and checks.

Ask a question about three previously simulated BSM2 aeration scenarios (S075, S100, S125). An interpreter turns it
into a structured request, code rules validate it, deterministic tools read the stored results, and every number in
the answer is a claim traced to its source file, JSON path and hash. A separate deterministic verifier checks the
explanation before you see it.

Use it from an AI assistant: this Space is also an MCP server (Streamable HTTP, JSON responses) at `/mcp`, with
three tools, `list_scenarios`, `ask_processguard` and `get_analysis`. For example, in Claude Code:
`claude mcp add --transport http processguard https://kadaru-processguard.hf.space/mcp`.
Each answer carries its claims with source files and hashes, the verifier's result and the model cost.

Source, architecture and tests: see the project repository.

History on this Space is ephemeral: it is cleared when the Space restarts.
