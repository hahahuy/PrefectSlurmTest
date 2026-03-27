# docs/ — Documentation Map

This folder contains four documents. They cover different audiences and serve different purposes.
Read this file first to find the right one.

---

## At a Glance

| Document | Audience | Purpose | Start here if… |
|---|---|---|---|
| **Prefect_Slurm.md** | New dev joining the project | Architecture + onboarding | You just cloned the repo and want to understand what exists and why |
| **quapp-pipeline.md** | Handler authors | Confirmed Quapp contract, quirks, API surface | You are writing or debugging a `handler.py` |
| **report.md** | Stakeholders / newcomers | Plain-English explainer, no code | You want to understand the value of this system without reading source |
| **suggestions.md** | Architects / roadmap discussion | Gaps + v2 design | You want to know what's missing and what to build next |

---

## Prefect_Slurm.md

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

## quapp-pipeline.md

**The authoritative handler-author reference.**

Covers the *confirmed, empirically tested* Quapp contract:
- `processing()` and `post_processing()` signatures and calling conventions
- Every attribute on the `qiskit.result.Result` object — what exists, what doesn't, what raises
- The JSON-tab rendering quirk (numeric-string keys → `[]`) and the `s_` prefix fix
- Backend details (device name, Aer version, noise model, default shots)
- Error classes: module-level exception vs. `processing()` exception vs. wrong return type
- Full probe history showing how each behaviour was discovered

**Source of truth if anything in `Prefect_Slurm.md` contradicts it** — this file documents what the live platform actually does, verified across 5 probe runs.

---

## report.md

**The document to hand to someone before they touch any code.**

Covers:
- What Slurm is, what Prefect is, why they are complementary (Sections 1–3)
- What the demo actually builds, how the four components fit together (Section 4)
- What this demo proves and what it explicitly does not prove (Sections 5–9)
- The dashboard as a UI prototype — what each panel represents in production Quapp (Section 10)
- Seven key design decisions with their rationale (Section 11)

Does **not** contain setup commands, function signatures, or code references.
Treat it as a design justification document — the answer to "why is this worth building?".

---

## suggestions.md

**The roadmap document — gaps and a prioritised plan for v2.**

Covers eleven improvement areas:
1. Provider abstraction layer (plugin interface for IBM, Braket, Azure, IonQ, Aer)
2. Intelligent job router (queue depth, cost, fidelity, topology)
3. Real Slurm integration + hybrid classical-quantum workflows
4. Persistent job database (PostgreSQL replacing disk store)
5. Result caching (hash-based, avoids re-running identical circuits)
6. Authentication + multi-tenancy + per-user quotas
7. Async callbacks / Prefect pause-resume (replaces polling for long QPU queues)
8. Circuit optimization pipeline (transpiler + noise-aware routing)
9. Cost tracking + budget enforcement
10. Structured logging + OpenTelemetry
11. Full v2 architecture diagram
12. **Environment templates** — curated, versioned dependency stacks per quantum provider; composable user-defined templates; lock-file-based reproducibility; automated freshness CI

Also contains five **quick wins** (low-effort, high-value changes with no architectural impact)
— all five were applied to the codebase on 2026-03-28 and are now reflected in `Prefect_Slurm.md`.

---

## How the Documents Relate

```
report.md
  "Why does this exist and what does it prove?"
       ↓
Prefect_Slurm.md
  "How does the current code actually work?"
       ↓ (when writing handlers)        ↓ (when planning what to build next)
quapp-pipeline.md               suggestions.md
"What API does the platform      "What's missing and how to fix it?"
 expose to my handler.py?"
```

`nhap.md` is a scratch / notes file — not intended as reference material.

---

## Keeping This Map Current

When you add a new document to `docs/`, add a row to the table at the top of this file
and a section below explaining its audience, purpose, and relationship to the others.
