# Roadmap

Development phases for the agentic day-trading tool. Each phase is a self-contained work package under [`phases/`](./phases/) designed so a coding agent can execute it in a single session.

**How to use this file:**
- Read [`PLAN.md`](./PLAN.md) first for full context (architecture, LLM stack, cost model, advanced tools).
- Pick the lowest-numbered unchecked phase. Read its phase file end-to-end.
- Execute it. When acceptance criteria are all green, tick the box here and commit.
- Do not skip phases unless their dependencies are already satisfied another way.

## Phase Status

| #  | Phase | File | Status | Progress | Depends on |
|----|-------|------|--------|----------|------------|
| 00 | Bootstrap | [phase-00-bootstrap.md](./phases/phase-00-bootstrap.md) | [x] | done | — |
| 01 | Data + News Pipeline | [phase-01-data-pipeline.md](./phases/phase-01-data-pipeline.md) | [x] | done | 00 |
| 02 | Signal Workers | [phase-02-signals.md](./phases/phase-02-signals.md) | [x] | done | 01 |
| 03 | Advanced Tools | [phase-03-tools.md](./phases/phase-03-tools.md) | [x] | done | 00, 01 |
| 04 | Multi-Agent Debate | [phase-04-agent-debate.md](./phases/phase-04-agent-debate.md) | [x] | done | 02, 03 |
| 05 | Execution + Paper Mode | [phase-05-execution.md](./phases/phase-05-execution.md) | [x] | done | 04 |
| 06 | Backtest Harness | [phase-06-backtest.md](./phases/phase-06-backtest.md) | [x] | 4/4 | 02, 04, 05 |
| 07 | Observability | [phase-07-observability.md](./phases/phase-07-observability.md) | [x] | 13/13 | 05 |
| 08 | Live Readiness | [phase-08-live-readiness.md](./phases/phase-08-live-readiness.md) | [ ] | 2/4 | 05, 06, 07 |
| 09 | Sector Impact Propagation | [phase-09-sector-impact-propagation.md](./phases/phase-09-sector-impact-propagation.md) | [ ] | not started | 01, 05 |
| 10 | Dashboard v2 (React) | [phase-10-dashboard-v2.md](./phases/phase-10-dashboard-v2.md) | [x] | 4/5 steps done | 05, 07 |

## Dependency Graph

```
00 Bootstrap
  │
  ├──▶ 01 Data + News
  │       │
  │       ├──▶ 02 Signals ────┐
  │       │                    │
  │       └──▶ 03 Tools ───────┤
  │                            ▼
  │                   04 Agent Debate
  │                            │
  │                            ▼
  │                   05 Execution ──┐
  │                            │      │
  │                            │      ▼
  │                            │  07 Observability
  │                            │      │
  │                            ▼      │
  │                   06 Backtest     │
  │                            │      │
  │                            └──┬───┘
  │                               ▼
  ├─────────────────▶ 08 Live Readiness
  │
  └─────────────────▶ 09 Sector Impact Propagation

05 Execution ──┐
               │
07 Observability ──┤
                   ▼
          10 Dashboard v2 (React)
```

## Rules of engagement for an executing agent

1. **One phase = one branch = one PR.** Create `phase-NN-short-slug` before starting.
2. **Never modify files outside the phase's "Deliverables" list** without updating the phase file first.
3. **Every phase ends with its acceptance tests green.** If a test can't pass due to upstream gaps, stop and document — don't skip.
4. **Keep secrets out of commits.** `.env` is gitignored from phase 00 onward.
5. **Phase files are the source of truth for scope.** `PLAN.md` is the vision; phase files are the contract.
6. **Reference, don't duplicate.** If a phase needs context from `PLAN.md`, link to the section — don't copy it.
7. **Update progress in both places.** Tick the phase-file checkboxes as work lands and keep the roadmap `Progress` column aligned with the current acceptance count.
