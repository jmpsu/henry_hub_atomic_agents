# GOLD-STANDARD ENGINEERING BENCHMARK & ANTI-BUSYWORK PROTOCOL

## 1. Verified Reference Benchmark: Autonomous `engine/cloudflare_ai.py` Unification
During the `quant-hub-build` migration, the autonomous agent unified split inference paths onto `engine/cloudflare_ai.py` (routed through `henry-hub-ai-gw`, `CONTEXT_WINDOW = 32768`, `MAX_TOKENS = 4096`, `DEFAULT_USER_AGENT = "henry-hub-atomic-agents/quant-hub-build"`), cutting `notice_analyst` latency from 900,640ms (local Ollama) to 207ms on `@cf/deepseek-ai/deepseek-v4.1-flash-1017` while keeping `agents/quant_risk.py` purely deterministic and preserving `numbers_grounded` checks and `llm_calls` SQLite telemetry.

## 2. How to Exceed & Expand on This Benchmark
- Leverage `henry-hub-ai-gw` (`50 RPM`, `cache_ttl: 3600`) for deterministic extraction/embedding calls while respecting the `<$5.00/mo` Neuron budget.
- Expand physical supply-stack fidelity, boil-off/bunker netbacks, point-in-time (`as_of`) revision lineage across `INP-01..22`, and parity across all 10 forward contracts (`NG`, `MNG`, `LNG`, `GPF`, `TFM`, `TTE`, `M`, `JKM`, `WAH`, `B`).

## 3. Anti-Pattern Filter: Pointless Changes to Reject
- No cosmetic churn (renaming working symbols or reformatting files without functional/performance gain).
- Never replace closed-form financial, thermodynamic, or risk math with LLM prompts.
- Stay on `quant-hub-build`; never introduce synthetic proxies or `yfinance`/`JKM=F` vendor shortcuts.
