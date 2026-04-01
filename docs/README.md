# docs/ — Documentation Map

Read this file first to find the right document.

---

## At a Glance

| Document | Audience | Purpose | Start here if… |
|---|---|---|---|
| **def-PrefectSlurm.md** | New dev joining the project | Architecture + onboarding | You just cloned the repo and want to understand what exists and why |
| **quapp-official-pipeline.md** | Handler authors | Confirmed Quapp contract, quirks, API surface | You are writing or debugging a `handler.py` |
| **old-suggestions.md** | Architects / roadmap discussion | Gaps + v2 design (2026-03-27) | You want to know what was missing and what to build next |
| **proposal.md** | ms. Thao | Refactoring the official Quapp handler processor pipeline | You are evaluating whether to refactor the official pipeline |
| **simp-proposal.md** | Mr Tai / Board / Shareholders | Executive brief on system improvements | You need a non-technical summary of the improvement case |
| **refactor-design.md** | Engineers / architects | Technical design for the Quapp handler processor refactor | You are implementing or reviewing the refactor |
| **report_market_20260401.md** | Architects / product | Market research + Quantum-Broker architecture redesign | You want competitive landscape and a redesign rationale |

---

## def-PrefectSlurm.md

**The primary technical reference for contributors.**

Covers:
- What each of the four components does (Prefect Server, Prefect Worker, Mock Slurm, Dashboard)
- The full job lifecycle from dashboard submission to histogram render
- Seven key design decisions and *why* each one was made
- The handler contract — what users write and the `counts_safe` requirement
- File map of the entire repository
- Environment variables
- How to run and test the system
- Known gaps
- Migration path to a real HPC cluster

**Reflects the current codebase**, including all quick-win improvements:
exponential backoff in polling, `circuit.qasm` artifacts, job TTL cleanup,
`quapp_utils.counts_safe()`, and `ProcessPoolExecutor` for Aer isolation.

---

## quapp-official-pipeline.md

**The authoritative handler-author reference.**

Covers the *confirmed, empirically tested* Quapp contract:
- `processing()` and `post_processing()` signatures and calling conventions
- Every attribute on the `qiskit.result.Result` object — what exists, what doesn't, what raises
- The JSON-tab rendering quirk (numeric-string keys → `[]`) and the `s_` prefix fix
- Backend details (device name, Aer version, noise model, default shots)
- Error classes: module-level exception vs. `processing()` exception vs. wrong return type
- Full probe history showing how each behaviour was discovered

**Source of truth if anything in `def-PrefectSlurm.md` contradicts it** — this file documents what the live platform actually does, verified across 5 probe runs.

---

## old-suggestions.md

**The original roadmap document — gaps and a prioritised plan for v2 (written 2026-03-27).**

Covers eleven improvement areas including provider abstraction, intelligent job routing,
real Slurm integration, persistent job database, result caching, auth/multi-tenancy,
async callbacks, circuit optimization, cost tracking, structured logging, and environment templates.

Also contains five **quick wins** — all five were applied to the codebase on 2026-03-28
and are now reflected in `def-PrefectSlurm.md`. Superseded for roadmap discussions
by `proposal.md` and `report_market_20260401.md`.

---

## proposal.md

**Refactoring proposal addressed to ms. Thao (2026-04-01).**

Argues why the official Quapp handler processing pipeline should be refactored and how to make it
work better for each user type. Covers current pain points, proposed contract changes, and
the rationale for the dual-contract approach (`processing` / `circuit_preparation_fn`).

---

## simp-proposal.md

**Executive brief for Mr Tai / Board / Shareholders (2026-04-01).**

Non-technical summary of the system improvement case. No code or implementation detail.
Intended to be read before `proposal.md` or `report_market_20260401.md`.

---

## refactor-design.md

**Technical design document for the Quapp handler processor refactor (2026-04-01, Draft).**

Source documents: `proposal.md` and the official pipeline report. Covers the architecture
decisions, dual-contract loading, ANALYSIS stage insertion, and `quapp_utils` extensions.
Status: draft, pending review.

---

## report_market_20260401.md

**Market research + Quantum-Broker architecture redesign report (2026-04-01).**

High-effort research (50 searches, 5 parallel agents) covering competitive landscape,
user needs, and a redesign plan for a production-grade Quantum-Broker architecture.

---

## How the Documents Relate

```
simp-proposal.md
  "Should we invest in improving this?" (board-level)
       ↓
proposal.md / report_market_20260401.md
  "What exactly should change and why?" (decision-makers + architects)
       ↓
refactor-design.md
  "How do we implement the refactor?" (engineers)
       ↓
def-PrefectSlurm.md          quapp-official-pipeline.md
  "How does the current          "What API does the platform
   code work?"                    expose to my handler.py?"
       ↓
old-suggestions.md
  "What did we plan for v2 back in March?" (historical reference)
```

---

## Internal / Agentic Artifacts

These are not reference material — they are working documents produced during sessions:

| Path | Contents |
|------|----------|
| `Handoff.md` | Latest session handoff |
| `handoff/` | Archived handoff documents |
| `superpowers/plans/` | Agentic implementation plans |
| `superpowers/specs/` | Agentic design specs |

---

## Keeping This Map Current

When you add a new document to `docs/`, add a row to the table at the top of this file
and a section below explaining its audience, purpose, and relationship to the others.
