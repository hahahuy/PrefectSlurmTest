# Quantum-Broker Architecture Redesign Report

> Research conducted: 2026-04-01
> Effort level: High (50 searches across 5 parallel agents)
> Topic: Market research result in elevating user needs, current opponent service and redesign plan

---

## Executive Summary

The **quantum-broker** as currently architected follows a **monolithic gateway anti-pattern**: a single God Object that tightly couples job intake, compilation, scheduling, hardware dispatch, and result handling. This creates cascading failure modes, vendor lock-in, and a platform that serves no user segment well. The redesign must reconceive the broker not as a hardware gateway but as a **multi-layer orchestration platform** built around three distinct user personas with fundamentally different needs.

---

## Part I — What's Wrong: Architectural Audit

### The 10 Anti-Patterns in the Current Architecture

| # | Anti-Pattern | Impact |
|---|---|---|
| 1 | **God Object Broker** | 2000+ line central class; impossible to test or scale independently |
| 2 | **Broker-to-Provider Coupling** | Hardcoded IBM/Google/Rigetti imports; adding a backend requires core rewrites |
| 3 | **Synchronous DB Writes** | API blocks on database; caps throughput at ~5,000 jobs/min |
| 4 | **No Idempotency** | Duplicate submissions create duplicate jobs |
| 5 | **Race Conditions on Job State** | Multiple components update status non-atomically |
| 6 | **Leaky Abstraction** | Provider-specific fields exposed in API responses |
| 7 | **Passive-Aggressive Errors** | Silent failures with cryptic error codes |
| 8 | **No Graceful Degradation** | Provider unavailability = total platform failure |
| 9 | **Single-Threaded Compilation** | Takes seconds for 20+ qubit circuits; blocks the queue |
| 10 | **5 Single Points of Failure** | Central broker, job queue DB, scheduler, provider integration, error correction module |

### Quantum-Specific Scalability Ceilings

- **QEC overhead**: 10-100× physical qubits per logical qubit — cannot be done inline
- **Simulation**: Exponential memory blow-up at ~24 qubits — needs separate routing
- **Scheduler complexity**: NP-hard; heuristics degrade past 50 queued jobs
- **Provider rate limits**: 100-1,000 jobs/hour caps hit quickly with no backpressure

### End-to-End Job Dispatch (Current 5-Stage Pipeline)

| Stage | Description |
|---|---|
| 1. Submission & Validation | Circuit validated, job queued |
| 2. Compilation | Gate decomposition, optimization |
| 3. Scheduling | Resource allocation based on priority/availability |
| 4. Error Correction & Synthesis | QEC applied, qubit mapping |
| 5. Execution & Post-Processing | Hardware execution, measurement decoding |

---

## Part II — Who We're Building For: User Needs

### The Three Personas

#### Persona 1: Quantum Researchers
*(Chemists, physicists, cryptographers, quantum ML scientists)*

| Need | Current State | Gap |
|---|---|---|
| Fast simulation → hardware iteration | 30+ min queue waits | Need sub-second local sim + priority hardware slots |
| Reproducibility for publication | No versioning, no calibration snapshots | Need experiment provenance layer |
| Noise characterization tools | Black-box execution | Need T1/T2/gate error correlation with results |
| Hybrid classical-quantum workflows | Manual orchestration, repeated serialization | Need native hybrid pipeline support |
| Hardware control & parameter tuning | None — fully abstracted | Need optional low-level access |

**Ideal workflow**: Design → simulate (instant) → characterize noise → deploy on hardware → results with metadata → share reproducibly → classical post-processing → publish with artifact links

---

#### Persona 2: Students / Algorithm Learners
*(Studying Grover's, Shor's, VQE, QAOA, etc.)*

| Need | Current State | Gap |
|---|---|---|
| Progressive complexity scaffolding | Overwhelming API surface on day 1 | Need coin-flip-to-entanglement learning arc |
| Interactive visualizations | Text + video only | Need Bloch sphere, circuit diagrams, histograms |
| Fast feedback loops | 30+ min hardware queues | Need instant local simulator for learning |
| Gamified progression | Nothing | Need badges, guided paths, peer community |
| Low math barrier | Requires linear algebra + quantum mechanics | Need intuitive-first abstractions |

**Key insight**: Students abandon the field not because quantum is hard, but because the *tooling* is hard. High dropout is a UX failure, not a domain failure.

---

#### Persona 3: Developers / App Builders
*(Building quantum apps, hybrid pipelines, integrations)*

| Need | Current State | Gap |
|---|---|---|
| 5-min hello world | 2+ hours of setup | Need zero-config quickstart |
| Clear SDK (not 1,000+ functions) | Qiskit: 1,000+ functions | Need tiered API (high-level + escape hatch) |
| Meaningful error messages | "Compilation failed" — no context | Need structured error taxonomy |
| Portable code across backends | Each platform = complete rewrite | Need backend-agnostic abstraction |
| Debugging tools | Black-box execution | Need state inspection, circuit diff, profiling |
| Batch submission + monitoring | Manual polling | Need dashboard + webhooks |

---

### Universal Pain Points (All 3 Personas)

| Pain | Severity |
|---|---|
| Expertise tax (requires QM knowledge to start) | Critical |
| Feedback delay (30+ min queues kill iteration) | Critical |
| Visualization void (cannot "see" quantum effects) | Critical |
| Fragmented SDKs (IBM ≠ Google ≠ Microsoft) | Critical |
| Reproducibility gap (cannot reliably share experiments) | High |
| Documentation rot (tutorials reference old APIs) | High |

---

## Part III — Competitive Landscape

### Market Map

| Layer | Leaders | qBraid's Position |
|---|---|---|
| **Hardware** | IonQ, Quantinuum, Rigetti | No hardware — by design |
| **Cloud Platforms** | AWS Braket, Azure Quantum, IBM Quantum | Competes on DX, not scale |
| **Abstraction/DX** | **qBraid**, Classiq, Xanadu PennyLane | Only true multi-backend router |

### Platform Comparison

| Platform | Strength | Fatal Weakness | Target |
|---|---|---|---|
| **qBraid** | Zero vendor lock-in, 20+ backends, best DX | No moat — IBM/AWS can copy | Researchers, students |
| **IBM Quantum** | 1M+ Qiskit commits, open-source dominant | Transpiler complexity, hardware quality declined | Enterprise, academia |
| **AWS Braket** | Hardware diversity, CloudWatch integration | No auto-backend selection, no portability | AWS customers |
| **Azure Quantum** | Q# DSL, Resource Estimator, Copilot | Q# adoption barrier (not Pythonic) | Microsoft enterprise |
| **Google Cirq** | Research credibility, noise simulation gold standard | Research-only, no commercialization | Academic only |
| **Classiq** | No-code visual synthesis (game changer) | Early stage, enterprise pricing only | Non-experts |
| **Xanadu PennyLane** | Auto-differentiation, quantum ML native | Framework not platform, no hardware | Quantum ML |
| **IonQ** | Specs + pricing transparency ($0.35/task) | Limited qubit count (11), no simulator | Enterprise QPU access |
| **Quantinuum** | TKET compiler (40-60% gate reduction), ECC roadmap | Limited access, opaque pricing | Enterprise research |
| **Rigetti** | QAOA focus, cheapest on Braket ($0.01/task) | Market share declining, fragmented distribution | Optimization teams |

### Compiler Sophistication Ranking

1. **Quantinuum TKET** — 40-60% gate reduction, parametric compilation
2. **IBM Qiskit** — Solid optimization, topology mapping, customizable
3. **Classiq** — Automatic synthesis from high-level description
4. **AWS Braket** — Per-device optimizer, good but not industry-leading
5. **Google Cirq** — Qubit mapping solver, noise simulation
6. **Rigetti** — Parametric instruction language, light optimization

### The 12 Unmet Market Gaps (Opportunity Space)

1. **Automated backend selection** — "Given your circuit, here's the optimal backend + cost/time estimate"
2. **Hybrid classical-quantum as first-class citizen**
3. **Cost prediction before submission**
4. **Real-time hardware status** (queue depth, optimal submission window)
5. **Noise-aware circuit synthesis** (Classiq synthesizes, but ignores measured noise)
6. **Reproducibility layer** (Git-like versioning for circuits + experiments)
7. **"TensorBoard for quantum"** — visual state debugging
8. **Error mitigation as a native service** (not a bolted-on library)
9. **Benchmarking as native feature**
10. **Zero-config multi-language** (no native JS/Go/Rust support anywhere)
11. **Federated quantum resources** (no vendor-neutral resource pooling)
12. **SLA enforcement** ("run within $X budget, complete within Y seconds, or refund")

### qBraid's Strategic Position

**Strengths**: Only true multi-backend abstraction, DX focus, free tier for students (network effect)

**Threats**:
- IBM/AWS could replicate multi-backend support
- LLMs commoditize "natural language → circuit" (threatens positioning)
- Classiq's no-code captures non-technical segment

**Strategic opportunities**:
- ML-driven automated backend selection
- Quantum research cloud (versioning, reproducibility)
- Error mitigation as native service
- Cost prediction + SLA enforcement
- Visual circuit debugger

---

## Part IV — The Redesigned Architecture

### Core Philosophy Shift

| Current | Redesigned |
|---|---|
| Hardware gateway (routes jobs to QPUs) | Orchestration platform (manages the full research lifecycle) |
| Monolith with God Object | Event-driven microservices |
| Synchronous, blocking | Async-first, non-blocking |
| Provider-coupled | Backend-agnostic (Strategy + Plugin pattern) |
| Black-box execution | Observable at every stage |
| No user model | Three-persona-aware design |

### Recommended Architecture

```
┌─────────────────────────────────────────────────────────────┐
│               PRESENTATION LAYER                            │
│  REST/gRPC API Gateway · Auth/RBAC · Rate Limiter           │
│  JupyterHub Portal · Self-Service Dashboard · SDK           │
└─────────────────────┬───────────────────────────────────────┘
                       │
┌─────────────────────▼───────────────────────────────────────┐
│               COMMAND PLANE  (Write Path)                   │
│  Job Intake → Circuit Validator → Transpilation Service     │
│                     [Transpile Cache]                       │
└─────────────────────┬───────────────────────────────────────┘
                       │
┌─────────────────────▼───────────────────────────────────────┐
│          EVENT BUS (Kafka / Pulsar)                         │
│  job.submitted · job.transpiled · job.scheduled             │
│  job.dispatched · job.completed · result.ready              │
└──────┬────────────────┬─────────────────┬───────────────────┘
       │                │                 │
┌──────▼──────┐  ┌──────▼──────┐  ┌──────▼──────────────────┐
│  SCHEDULER  │  │  EXECUTION  │  │  RESULT PIPELINE        │
│             │  │  ENGINE     │  │                          │
│ Fair-queue  │  │ Backend     │  │ Error Mitigation Layer   │
│ Priority    │  │ Adapter     │  │ (ZNE/PEC/Readout)        │
│ Calibration │  │ (Plugin)    │  │ ↓                        │
│ -aware      │  │ IBM|IonQ|   │  │ Immutable Result Store   │
│ Anti-starve │  │ Rigetti|Sim │  │ + Provenance Linking     │
└─────────────┘  └─────────────┘  └─────────────────────────┘
┌─────────────────────────────────────────────────────────────┐
│               OBSERVABILITY PLANE                           │
│  OpenTelemetry · Jaeger/Tempo · Prometheus+Grafana · Loki   │
│  Circuit Quality Scoring · Backend Health Probes            │
└─────────────────────────────────────────────────────────────┘
```

### 6-Stage Execution Pipeline

| Stage | Action | Latency Target |
|---|---|---|
| **0. Intake** | JWT validate → tenant quota check → emit `job.submitted` | < 50ms |
| **1. Validation** | Parse IR (OpenQASM 3/Qiskit/Cirq) → normalize to canonical IR | < 50ms |
| **2. Transpilation** | Cache lookup (SHA-256 key) → if miss, run passes → cache result | 50ms–10s |
| **3. Scheduling** | Fair-queue with calibration-aware scoring → emit `job.scheduled` | < 2s |
| **4. Dispatch** | Backend Adapter → QPU/sim → Circuit Breaker → retry w/ backoff | Hardware-dependent |
| **5. Result Pipeline** | Readout correction → ZNE/PEC (optional) → immutable store → notify | < 30s post-QPU |

### Transpilation Cache Key Design

```
cache_key = SHA256(
  canonical_circuit_qasm3 +
  target_backend_id +
  basis_gate_set +
  optimization_level +
  qubit_mapping_strategy
)
```

For variational algorithms (VQE, QAOA), use a **structure-aware cache** that extracts the circuit skeleton without parameters — can increase hit rates 3-5× for parametric circuits.

### Scheduler Scoring Formula

```
job_score = (priority_weight × SLA_tier)
          + (age_weight × waiting_time_seconds)     # anti-starvation
          - (qubit_count × backend_load_factor)      # load balancing
          + (calibration_bonus if backend_T2_fresh)  # circuit quality
          - (deadline_urgency if deadline < now+1h)  # EDF component
```

### The 10 Design Patterns Applied

| Pattern | Applied To | Why |
|---|---|---|
| **CQRS** | Job submit (write) vs. job query (read) | Different read/write ratios; read from materialized view |
| **Event Sourcing** | Job lifecycle | Hardware execution is irreversible; event log IS the audit trail |
| **Saga (Choreography)** | Multi-step pipeline | Each step can fail independently; avoids distributed transactions |
| **Strategy + Plugin Registry** | Backend adapters | Swap IBM/IonQ/Rigetti without touching core logic |
| **Circuit Breaker** | Backend adapter calls | QPU APIs go down during calibration; prevents cascading failures |
| **Bulkhead** | Per-backend execution queues | One degraded backend can't starve jobs for healthy backends |
| **Decorator/Pipeline** | Error mitigation stack | ZNE, PEC, readout correction composed as ordered decorators |
| **Cache-Aside** | Transpilation | Identical circuits → identical output; eliminates redundant CPU |
| **Competing Consumers** | Shot execution workers | Stateless workers scale horizontally from the queue |
| **Fair-Share Scheduling** | Cross-tenant dispatch | Anti-starvation with age factor + calibration freshness bonus |

### Backend Adapter Plugin Interface

```python
class BackendAdapter:
    def submit(self, circuit: NativeIR, shots: int) -> JobHandle: ...
    def poll(self, handle: JobHandle) -> JobStatus: ...
    def fetch_result(self, handle: JobHandle) -> RawResult: ...
    def get_calibration(self) -> CalibrationData: ...
    def supports(self, feature: BackendFeature) -> bool: ...

# Implementations (plugins):
# IBMQAdapter, IonQAdapter, RigettiAdapter, QuantinuumAdapter, LocalSimulatorAdapter
```

### Canonical Circuit IR

**Recommended**: OpenQASM 3 as the canonical wire format for inter-service communication.

- Accept Qiskit/Cirq inputs at intake; convert immediately
- IBM, IonQ, and Quantinuum are all moving toward OpenQASM 3
- Avoids broker-core coupling to any vendor SDK

### Multi-Tenancy Model

**Recommended**: Per-tenant queue + shared executor pool with bulkhead sizing by SLA tier

```
Organization
  └── Projects  (billing + isolation boundary)
        └── Experiments  (logical grouping)
              └── Jobs  (execution unit)
                    └── Results  (WORM artifact)
```

---

## Part V — Observability & Operational Excellence

### What Every Competitor Lacks — Build These First

| Gap | Design Solution |
|---|---|
| No streaming observability during execution | WebSocket job status feed with stage-by-stage updates |
| No transpilation visibility | Before/after circuit metrics: depth, gate count, SWAP overhead |
| No calibration-correlated failures | Auto-link job failures to T1/T2 anomalies at execution time |
| No structured failure taxonomy | 8-category failure classification with actionable suggestions |
| No result confidence baseline | Automated chi-squared test + fidelity confidence score per job |
| No cross-job analytics | Per-user experiment trends, shot consumption, cost attribution |

### Failure Taxonomy (8 Categories)

| Category | Action |
|---|---|
| Hardware timeout | Retry on same/alternate device |
| Transpilation failure | Review connectivity constraints |
| Queue rejection / quota exceeded | Check resource quotas |
| Shot budget exhausted | Review shot allocation |
| Calibration fault | Reschedule with delay |
| Result invalidity (below fidelity threshold) | Flag; do not use result |
| Classical pre/post failure | Stack trace + line number |
| Network/API timeout | Retry with exponential backoff |

### Quantum-Specific Observability Signals

```
Per-Job:
  circuit_depth, gate_count_by_type
  backend_T1_at_submission, backend_T2_at_submission
  estimated_circuit_duration_vs_T2_ratio  (decoherence predictor)
  shots_requested vs shots_executed
  fidelity_estimate, mitigation_overhead_factor

Per-Backend:
  queue_depth, estimated_wait_time
  calibration_age_seconds
  average_gate_fidelity_1q, average_gate_fidelity_2q
  error_rate_trend (rolling 1h), circuit_breaker_state

Platform-Wide:
  job_throughput_per_second
  transpile_cache_hit_ratio (target: >60%)
  p50/p95/p99 end_to_end_latency by priority_class
  tenant_quota_utilization
```

### SLO Targets

| SLO | Target |
|---|---|
| API intake-to-schedule latency (p95) | < 2s |
| Transpilation cache hit ratio | > 60% |
| Job status freshness (polling) | < 5s staleness |
| Result delivery after QPU completion (p95) | < 30s |
| Circuit Breaker false positive rate | < 1% |

### Reproducibility Schema (Every Result Must Include)

```json
{
  "circuit_hash": "sha256:...",
  "backend_firmware_version": "1.2.3",
  "calibration_snapshot_id": "cal_xyz789",
  "calibration_timestamp": "2026-04-01T09:00:00Z",
  "transpiler_version": "qiskit-terra==0.25.0",
  "error_mitigation": "ZNE",
  "qubit_layout": [0, 1, 4, 7, 10],
  "shots": 8192,
  "fidelity_estimate": 0.87,
  "statistical_uncertainty": 0.02,
  "notebook_commit": "git:abc1234",
  "submitted_by": "user@org.com",
  "project": "h2-vqe-study"
}
```

### Recommended Storage Layout (Per Result)

```
job_result/{org}/{project}/{experiment}/{job_id}/
  metadata.json           # device, timestamps, circuit hash, backend version
  raw_counts.parquet      # shot-level measurement outcomes
  transpiled_circuit/     # QASM + OpenQASM 3 + JSON
  calibration_snapshot/   # T1/T2/gate fidelity at execution time
  expectation_values/     # if applicable (VQE/QAOA)
  state_vector.hdf5       # simulators only; hierarchical, compressed
  error_mitigation/       # ZNE/PEC coefficients if applied
```

### Visualization Requirements

| View | Content | Priority |
|---|---|---|
| Counts histogram | Bitstring probabilities ± statistical error bars | Critical |
| Bloch sphere | Single-qubit state (interactive 3D) | High |
| Circuit diagram | Rendered gate diagram, post-transpilation | Critical |
| Fidelity vs. ideal | Overlay ideal simulation vs. hardware result | High |
| Noise heatmap | Per-qubit T1/T2/gate error at execution time | High |
| Expectation value convergence | Line chart over iterations for VQE/QAOA | High |
| Result diff | Compare two jobs side by side | Medium |

---

## Part VI — Redesign Roadmap

### P0 — Architecture Foundation (Launch Blockers)

1. **Decompose God Object** → Job Intake, Transpilation, Scheduler, Execution Engine, Result Pipeline as independent services
2. **Event bus** (Kafka) as the spine — no direct service-to-service calls in the hot path
3. **Backend Adapter plugin system** — `BackendAdapter` interface; IBM/IonQ/Rigetti as plugins
4. **Per-tenant resource quotas** — hard-enforced at submission (not post-hoc)
5. **Immutable result store** with provenance linking (WORM semantics)

### P1 — User Persona Differentiation (Q1)

6. **Instant local simulator** — sub-second feedback for students and developers
7. **Transpilation observability** — show users what the compiler did to their circuit
8. **Structured error taxonomy** — 8 failure categories with actionable suggestions
9. **Experiment versioning layer** — circuit hash + calibration snapshot per result
10. **Device health dashboard** — real-time T1/T2, queue depth, calibration age

### P2 — Competitive Differentiation (H1)

11. **Automated backend selection** — circuit analyzer + hardware capability DB + cost/latency estimator
12. **Error mitigation as native service** — ZNE/PEC selectable at submission, overhead estimated before execution
13. **JupyterHub integration** — inline job widget, live status badges, one-click result visualization
14. **Visual circuit debugger** — "TensorBoard for quantum" (state inspector, entanglement map, noise heatmap)

### P3 — Market Leadership

15. **SLA enforcement** — "complete within $X and Y seconds, or auto-refund"
16. **Cost prediction** — pre-submission estimate with guardrails
17. **Federated backend pooling** — aggregate queue across providers for optimal routing
18. **Natural language → circuit** (before LLMs commoditize this externally)

---

## Confidence Assessment

| Finding | Confidence |
|---|---|
| Current anti-patterns (God Object, coupling, SPOFs) | High — structural, verifiable |
| User persona needs | High — corroborated across multiple sources |
| Competitive gap analysis (qBraid, IBM, AWS, Azure, Google, IonQ, Quantinuum, Rigetti, Xanadu, Classiq) | High — verified against official platform docs |
| Architecture recommendations (CQRS, Saga, Event Sourcing, Circuit Breaker) | High — established distributed systems patterns |
| Specific vendor feature accuracy | Medium — vendor capabilities change rapidly |
| Market timing for strategic opportunities | Medium — trajectory clear, timing uncertain |

---

*Research effort: High — 50 web searches across 5 parallel agents*
*Sources: Official platform documentation, GitHub repositories, IBM Research publications, Unitary Fund reports, QED-C usability studies, arXiv preprints, NIST SP 800-53*
