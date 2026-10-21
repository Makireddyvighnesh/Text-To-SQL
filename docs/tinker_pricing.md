# Tinker pricing (fetched 2026-10-21)

Source: https://tinker-docs.thinkingmachines.ai/tinker/models/#pricing-terms. USD per 1M tokens. Prefill = input, Sample = output, cached prefill = 80% off prefill. `:peft:` extended-context variants cost more for training only. MoE priced by active params. Checkpoint storage $0.10/GB/month.

| Model | Prefill | Sample | Train (std ctx) | AA Intelligence Index |
|---|---|---|---|---|
| GLM-5.3 | 3.78 | 12.15 | 14.58 (256K) | 45 (max) |
| DeepSeek-V4.1-Flash-1017 | 0.60 | 3.60 | 4.98 (256K) | 45 (max) |
| GLM-5.3-Flash | 0.84 | 2.11 | 5.58 (256K) | 42 |
| Qwen3.8-27B | 0.6975 | 5.595 | 4.103 | 34 (xhigh) |
| Kimi-K2.6 | 2.205 | 5.49 | 4.84 | 27 |
| Inkling (50% off, limited) | 1.87 | 4.68 | 5.61 | 25 (xhigh) |
| Inkling-Small (50% off) | 0.58 | 1.44 | 1.73 | 26 |
| Nemotron-3-Ultra-550B (50% off) | 1.80 | 6.225 | 5.478 | 23 |
| Qwen3.5-397B-A17B | 1.65 | 7.50 | 6.60 | 18-21 |
| Qwen3.6-35B-A3B | 0.45 | 1.335 | 1.177 | 15-18 |
| Qwen3.5-9B | 0.30 | 0.807 | 1.463 | |
| **Qwen3.5-4B** | 0.33 | 1.005 | 0.737 | |
| Qwen3-8B | 0.195 | 0.60 | 0.44 | |
| GPT-OSS-120B | 0.33 | 0.84 | 0.737 | 12 (high) |

Retiring Oct 23: Qwen3.6-27B, DeepSeek-V3.1, Nemotron-3-Nano-30B. AA scores from https://artificialanalysis.ai/leaderboards/models (no index version shown on the page).

Approximate spend so far on Qwen3.5-4B: CoT dev run = 6.38M prefill + 1.46M sample = ~$3.6.
