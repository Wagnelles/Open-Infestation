# How this project is operated (LLM usage note)

This work is a fun project for my Software Engineering bachelor studies. It is being produced as proof of concept for weeks worth of orchestration research for ultra low-cost LLM agents, making them abide by frozen contracts and independent verification built into every step, with the goal of proving that such models can already perform real, long-time engineering work with the same, or very close, reliability than bigger, expensive models. At a fraction of their price. If you put in the time to make them behave, that is 😅

As of the time I'm writing this, this project has consumed roughly 3 billion tokens at the cost of $7.96.

This is how much it would cost on frontier models:

| Model | Input | Cached input | Output | No caching | With 80% cache hits* |
|---|---|---|---|---|---|
| Claude Sonnet 5.6 | $2 | $0.10 | $10 | ≈ $10,800 | ≈ $7,200 |
| Claude Opus 5.6 | $4 | $0.20 | $20 | ≈ $21,600 | ≈ $14,300 |
| GPT-5.6 Sol | $5 | $0.50 | $30 | ≈ $30,000 | ≈ $21,400 |
| Claude Fable 5.2 (top tier) | $8 | $0.20 | $40 | ≈ $43,200 | ≈ $28,200 |

<small>*Per million tokens, current official list prices (Anthropic pricing page; OpenAI GPT-5.6 Sol page, checked Dec 2026). Estimates assume an 80/20 input/output split over 3B tokens — typical for tool-heavy agent work like this. The cached column assumes 80% of input tokens are cache reads (Anthropic charges 0.025×–0.05× base input for reads on current models; OpenAI charges $0.50/MTok cached input for GPT-5.6 Sol), with cache-write premiums amortized over the long session. Even at 95% cache hits the totals only fall a further ~10%, because output tokens — the majority of the cost at frontier prices — cannot be cached. (The 50% Batch API discount doesn't apply: interactive agent loops can't wait for batches.)*</small>

Safety rules are part of the method, because each was paid for by a real incident: files are spliced only after reading both block and target fully into memory, with size assertions afterwards (a past splice ordering bug truncated a 600 KB test file to zero bytes, and it was recovered by replaying the session's edit log); experiment copies in `/tmp` contain only seven named files, never a wholesale tree copy; the original game files are read-only and guarded by before/after timestamp markers.

Continuity is externalized rather than assumed: every slice ends with a four-gate verdict (technical / integration / semantic / falsification) and a per-subagent receipt table (who audited, by which route and effort, with what verdict), and `TRIAGE.md` accumulates the full history in numbered sections. When a session's context is compacted, a handoff note carries the state forward and is deleted once recovered — the workspace stays clean and nothing depends on any single conversation's memory.

That is why, 493 slices in, every claim in `TRIAGE.md` can be pointed back to a disassembly address, a passing test, and an independent auditor's signature. The experiment's wager is simple: the bottleneck in serious software work was never raw model size — it was the discipline around the model. This project is the evidence.
