# Autoscaling
  The real-world answer most HPC teams use Profile on small data, then submit at scale.
  Step 1: run job on 1% of data → measure peak memory + time
  Step 2: extrapolate → if 1% used 2GB in 10min, 100% needs ~200GB in ~1000min (with some padding)Step 3: submit real job with informed resource request
  Slurm is designed for predictable batch workloads, not elastic cloud-style auto-sizing. For truly dynamic resource needs, teams move to Kubernetes (which does bin-packing and autoscaling natively) or cloud spot instances — often with Prefect still as the orchestrator on top. 

---
# The report 
report.md Is a plain-language explainer document — it answers three questions for anyone new to the project:

1. Background — What are Prefect and Slurm, and why do they work together (Sections 1–3)
2. What we built — What the demo actually is, how the four components fit together, what the job payload does (Sections 4–5)
3. So what? — Does this matter beyond the demo: what it proves, how far it is from a real HPC deployment, what would need to change (Sections 6–11)        

---

It is NOT:    
- A setup guide (no install commands, no "run this to start")
- A code reference (no API docs, no function signatures)                  
- A spec (the spec already exists at docs/superpowers/specs/2026-03-27-prefect-slurm-demo-design.md)
  
It IS:
- The document you hand to a new team member before they touch any code
- The document you share with a stakeholder to justify why this approach is worth pursuing
- The document that connects the demo back to Quapp — making clear that this isn't a toy, it's running real Quapp code and producing real Quapp output

---
One-line version: "Here is what Prefect and Slurm are, here is what we built with them, and here is why it matters for Quapp."