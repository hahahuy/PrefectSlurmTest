# System Improvement Proposal — Executive Brief

> For: Mr Tai / Board / Shareholders
> Date: 2026-04-01

---

## What the System Does Today

- Our platform receives experiment requests, runs them on quantum computing hardware (not yet) and high performance computer (HPC) servers, and returns structured results to the user.
- It supports **5 hardware providers** (including IBM Quantum and two international research machines), runs **20 jobs simultaneously**, and returns a report covering result counts, timing, and job details.

---

## Current Production Status

- **The system is live, stable, and working.** No production incidents are pending.
- This proposal addresses future-proofing and user retention — not emergency fixes.
- **Nothing in production changes** until each improvement is reviewed, tested, and approved.

---

## Who Uses It and What They Need

- **Scientists** — Run real experiments on hardware to produce published research. They need every result to be traceable and reproducible — identical conditions must produce comparable outcomes.
- **Academic Users** — Students and learners who practice algorithms on a simulator (a software imitation of quantum hardware, safe and free). They need fast feedback and clear output.
- **Integration Partners** — Technical teams who build new connections to the platform or add new hardware providers. They need a stable, well-defined interface to work against without touching our core system.

---

## Where We Currently Fall Short

1. **Reproducibility risk for Scientists** — If the physical hardware recalibrates (adjusts its own settings, which happens routinely) between two runs of the same experiment, we have no record of which hardware state produced which result. **This could make published results uncheckable and put grant compliance at risk.**
2. **User confusion hurts onboarding and retention** — When a job fails, every type of failure looks identical. A hardware outage, a quota limit, and a user coding mistake all return the same generic error. **Scientists and Academic Users cannot tell whether to fix their work or simply wait and retry — increasing drop-off.**
3. **Partner extensibility is blocked** — Adding a new hardware provider today requires editing the core of our system directly. **Integration Partners cannot extend the platform independently; every addition requires our engineering team, creating a bottleneck.**
4. **Long-running jobs have no health signal** — Jobs running on IBM Cloud or the RIKEN machine (Japanese quantum system) poll silently with no progress updates. If the connection hangs, **the platform sees a frozen job with no alert, and Scientists have no way to know whether to wait or resubmit.**
5. **No autocomplete or guidance for handlers** — The information a user needs to run an experiment is hidden inside the system and not visible to tools or editors. **This slows down every new Scientist or Academic User and increases support burden.**

---

## What We Propose to Change

*Ordered from lowest to highest risk. Changes 1–3 are independent and can ship separately.*


| Priority | What Changes                                                                                                                                         | Who Benefits         | Risk                                                                                      |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- | ----------------------------------------------------------------------------------------- |
| **1**    | Make experiment inputs visible and documented (pass context explicitly instead of hiding it inside the system)                                       | All three groups     | **Low** — adds information, changes nothing existing                                      |
| **2**    | Record hardware calibration state and circuit details (the "translation steps" the system applies before sending to hardware) alongside every result | Scientists           | **Low** — collects data already available; only adds new fields to the report             |
| **3**    | Classify failures by type — hardware fault, quota limit, coding error, etc. — so users receive actionable guidance                                   | All three groups     | **Low** — new error categories sit alongside the existing error path, nothing removed     |
| **4**    | Plugin interface for new hardware providers (Integration Partners register a new provider themselves without touching our core code)                 | Integration Partners | **Medium** — restructures the provider registration layer; planned as a versioned rollout |
| **5**    | Progress heartbeats and automatic retry logic for long-running jobs on IBM Cloud / RIKEN                                                             | Scientists           | **Medium** — updates two device connectors; full regression testing before release        |


---

## What We Are NOT Changing

- The **five-stage job pipeline** (the sequence our system follows from receiving a request to delivering a result) — it is sound and stays exactly as-is.
- The **job scheduling and process management** layer — no changes.
- Any **existing integrations or APIs** (the connection points our partners already use) — fully preserved.
- Any **production configuration, credentials, or deployment infrastructure.**

The system is correct today. These proposals close the gap between correct and **durable** — ensuring results remain publishable, users remain confident, and partners remain self-sufficient as the platform grows.