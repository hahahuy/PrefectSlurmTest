# docs/ — Documentation Map

Read this file first to find the right document.

---

## At a Glance

| Document | Audience | Purpose | Start here if… |
|---|---|---|---|
| **overview.md** | New dev joining the project | Architecture + onboarding | You just cloned the repo and want to understand what exists and why |
| **quapp-official-pipeline.md** | Handler authors | Confirmed Quapp contract, quirks, API surface | You are writing or debugging a handler |
| **comparison-PA-vs-PA2.md** | Architects | Plan A vs Plan A-2 design comparison | You want to understand the tradeoffs between the two ingestion strategies |

---

## overview.md

**The primary technical reference for contributors.**

Covers:
- What each of the four components does (Prefect Server, Prefect Worker, Mock Slurm, Dashboard)
- The full job lifecycle from dashboard submission to histogram render
- Key design decisions and *why* each one was made
- The handler contract — what users write and the `counts_safe` requirement
- File map of the entire repository
- Environment variables
- How to run and test the system
- Migration path to a real HPC cluster

---

## quapp-official-pipeline.md

**The authoritative handler-author reference.**

Covers the *confirmed, empirically tested* Quapp contract:
- `processing()` and `post_processing()` signatures and calling conventions
- Every attribute on the `qiskit.result.Result` object — what exists, what doesn't, what raises
- The JSON-tab rendering quirk (numeric-string keys → `[]`) and the `s_` prefix fix
- Backend details (device name, Aer version, noise model, default shots)
- Error classes: module-level exception vs. `processing()` exception vs. wrong return type

**Source of truth if anything in `overview.md` contradicts it** — this file documents what the live platform actually does.

---

## comparison-PA-vs-PA2.md

**Design comparison between Plan A and Plan A-2 ingestion architectures.**

Covers the tradeoffs between the two approaches to multi-language handler ingestion,
including conversion graph design, subprocess model, and path to C.

---

## Internal / Agentic Artifacts

These are not reference material — working documents produced during sessions:

| Path | Contents |
|------|----------|
| `dev2-Handoff.md` | Latest session handoff |
| `handoff/` | Archived handoff documents |

---

## Keeping This Map Current

When you add a new document to `docs/`, add a row to the table at the top of this file
and a section below explaining its audience, purpose, and relationship to the others.
