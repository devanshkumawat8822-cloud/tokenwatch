# tokenwatch

![CI](https://github.com/devanshkumawat8822-cloud/tokenwatch/actions/workflows/ci.yml/badge.svg)
![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

**Zero-cost, local-first AI Subscription & Cost Guardian.**  
Track your AI coding spend across projects and models, catch silent token burns early, and **automatically fall back to a local Ollama model** the second your daily budget hits 100%.

- **0 dependencies** — Pure Python standard library (`Python 3.9+`)
- **100% local & private** — No cloud account, no telemetry, local SQLite (`~/.tokenwatch/usage.db`)
- **Deduplicated log scanning** — Avoids double-counting repeated streaming usage lines in Claude Code JSONL logs
- **USD + INR support** — Built for global and Indian devs
- **Auto-fallback proxy** — Stop surprise API bills while sleeping or running agents
- <img width="1212" height="993" alt="2026-12-30 18_16_05-NVIDIA GeForce Overlay2" src="https://github.com/user-attachments/assets/e12df956-2da3-410c-9f9c-3e04d701d3d7" />


## Instant Preview

```bash
python3 tokenwatch.py report --demo --currency INR
```

```text
══════════════════════════════════════════════════════════════
 tokenwatch — AI Cost Guardian [DEMO MODE]
══════════════════════════════════════════════════════════════
  Today Spend   : ₹149.64 / ₹172.00
                  █████████████████████░░░   87.0%
  Month Spend   : ₹1,840.40 / ₹2,580.00
                  █████████████████░░░░░░░   71.3%

  WARNING: Daily spend crossed 80% of budget.

  Top Projects (This Month)
  --------------------------------------------------------
  saas-checkout          ██████████    18.40M   ₹1,014.80
  tokenwatch             ████░░░░░░     6.20M     ₹425.70
  portfolio-next         ██░░░░░░░░     4.10M     ₹245.10
  whatsapp-bot           ██░░░░░░░░     2.30M     ₹154.80
══════════════════════════════════════════════════════════════
```

## Quick Start (30 seconds)

```bash
git clone https://github.com/devanshkumawat8822-cloud/tokenwatch.git
cd tokenwatch

# Run tests
python3 -m unittest discover -s tests -v

# Scan local Claude Code logs & view dashboard
python3 tokenwatch.py scan

# Set your daily budget & currency (values respect the currency flag!)
python3 tokenwatch.py config --currency INR --daily-budget 200 --monthly-budget 2500

# Start the Cost-Guardian Proxy (auto-falls back to local Ollama)
python3 tokenwatch.py proxy --port 8787 --daily-budget 2.0 --fallback-model qwen2.5-coder
```

## Commands

| Command | Description |
| :--- | :--- |
| `tokenwatch scan` | Scans local `~/.claude/projects/**/*.jsonl` logs (deduplicated) |
| `tokenwatch report` | Shows daily/monthly budget dashboard (`--demo`, `--currency INR`) |
| `tokenwatch log` | Logs usage manually for Cursor, Codex, Gemini, or custom scripts |
| `tokenwatch proxy` | Local OpenAI-compatible proxy with auto-fallback to Ollama + `/health` |
| `tokenwatch config` | Sets budgets, currency, FX rate, and fallback model |
| `tokenwatch export` | Exports usage to CSV for client billing |

## Notes
- Pricing defaults in `prices.json` are editable estimates — verify against your provider's latest pricing pages.
- In `v0.1`, the Cost-Guard proxy logs token usage for **non-streaming** requests (streaming passthrough is on the roadmap).

## Roadmap
- [ ] Streaming SSE passthrough + live token counting in proxy mode
- [ ] Built-in log parsers for Codex CLI, Gemini CLI & OpenCode
- [ ] macOS / Linux / Windows menu-bar & desktop notifications at 80%

## Author
Created by **Aman Kumawat** ([@devanshkumawat8822-cloud](https://github.com/devanshkumawat8822-cloud)).

## License
[MIT](LICENSE)
