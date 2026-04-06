"""
QAOA MaxCut handler — Option C (full variational loop in processing).

Algorithm
---------
Quantum Approximate Optimisation Algorithm (QAOA) applied to the MaxCut
problem on an undirected graph.

1. Build a parametric p-layer QAOA circuit:
     - Cost unitary: for each edge (u,v), apply RZZ(2*gamma_k) gate.
     - Mixer unitary: RX(2*beta_k) on every qubit.
   Parameters: gamma_0..gamma_{p-1}, beta_0..beta_{p-1}  (2p total).

2. Optimise with COBYLA (scipy) by evaluating the expected cut value
   <C> = sum_{(u,v)} P(bits u != v) from the statevector simulator.

3. After convergence run a final shot-based simulation to collect counts.

4. For each measured bitstring compute the cut value = edges whose
   endpoints have different bits.  Report the best bitstring found.

Payload keys
------------
{
    "edges":     [[0,1],[1,2],[2,3],[3,0]],
    "n_nodes":   4,
    "p":         2,
    "optimizer": "COBYLA",
    "max_iter":  200
}

Output keys
-----------
best_cut_value, max_possible_cut, approximation_ratio, best_bitstring,
cut_histogram, n_iterations, optimal_params
"""

import numpy as np
from scipy.optimize import minimize

from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector
from qiskit_aer import AerSimulator

# ── shared state between processing() and post_processing() ──────────────────
_cache = {}

# ── helpers ───────────────────────────────────────────────────────────────────

def _build_qaoa_circuit(n_nodes: int, edges: list, p: int) -> tuple[QuantumCircuit, ParameterVector, ParameterVector]:
    """Return (circuit, gammas, betas) with unbound parameters."""
    gammas = ParameterVector("γ", p)
    betas  = ParameterVector("β", p)

    qc = QuantumCircuit(n_nodes, n_nodes)

    # Initial state: equal superposition
    qc.h(range(n_nodes))

    for k in range(p):
        # Cost unitary — ZZ coupling for every edge
        for u, v in edges:
            qc.rzz(2 * gammas[k], u, v)

        # Mixer unitary — X rotation on every qubit
        for q in range(n_nodes):
            qc.rx(2 * betas[k], q)

    qc.measure(range(n_nodes), range(n_nodes))
    return qc, gammas, betas


def _cut_value(bitstring: str, edges: list) -> int:
    """Number of edges (u,v) where bits u and v differ."""
    total = 0
    for u, v in edges:
        # Qiskit bit order: rightmost char = qubit 0
        n = len(bitstring)
        bit_u = int(bitstring[n - 1 - u])
        bit_v = int(bitstring[n - 1 - v])
        total += bit_u != bit_v
    return total


def _brute_force_max_cut(n_nodes: int, edges: list) -> int:
    best = 0
    for mask in range(1 << n_nodes):
        cut = sum(
            ((mask >> u) & 1) != ((mask >> v) & 1)
            for u, v in edges
        )
        if cut > best:
            best = cut
    return best


def _expected_cut(params: np.ndarray, qc: QuantumCircuit,
                  gammas: ParameterVector, betas: ParameterVector,
                  edges: list, n_nodes: int,
                  sv_sim: AerSimulator) -> float:
    """Evaluate –<C> (negated for minimisation) using the statevector simulator."""
    p = len(gammas)
    param_dict = {}
    for k in range(p):
        param_dict[gammas[k]] = params[k]
        param_dict[betas[k]]  = params[p + k]

    bound = qc.assign_parameters(param_dict)
    # Remove measurements for statevector evaluation
    bound_sv = bound.remove_final_measurements(inplace=False)
    bound_sv.save_statevector()

    job    = sv_sim.run(bound_sv)
    sv     = np.array(job.result().get_statevector())
    probs  = np.abs(sv) ** 2

    exp_cut = 0.0
    for idx, prob in enumerate(probs):
        if prob < 1e-15:
            continue
        bitstring = format(idx, f"0{n_nodes}b")[::-1]  # qubit-0 first
        exp_cut += prob * _cut_value(bitstring[::-1], edges)

    return -exp_cut  # negate: COBYLA minimises


def counts_safe(counts: dict) -> dict:
    return {"s_" + k: v for k, v in counts.items()}


# ── Option C entry points ─────────────────────────────────────────────────────

def processing(invocation_input):
    payload   = invocation_input if isinstance(invocation_input, dict) else invocation_input.input
    edges     = [tuple(e) for e in payload["edges"]]
    n_nodes   = int(payload["n_nodes"])
    p         = int(payload.get("p", 1))
    max_iter  = int(payload.get("max_iter", 200))

    qc, gammas, betas = _build_qaoa_circuit(n_nodes, edges, p)

    sv_sim = AerSimulator(method="statevector")

    # COBYLA starting point: small random values
    rng    = np.random.default_rng(42)
    x0     = rng.uniform(0, np.pi, 2 * p)

    iteration_count = [0]

    def objective(params):
        iteration_count[0] += 1
        return _expected_cut(params, qc, gammas, betas, edges, n_nodes, sv_sim)

    result = minimize(
        objective,
        x0,
        method="COBYLA",
        options={"maxiter": max_iter, "rhobeg": 0.5},
    )

    optimal_params = result.x.tolist()

    # Final shot-based run with optimised parameters
    shot_sim   = AerSimulator()
    param_dict = {}
    for k in range(p):
        param_dict[gammas[k]] = optimal_params[k]
        param_dict[betas[k]]  = optimal_params[p + k]

    bound_final = qc.assign_parameters(param_dict)
    job_final   = shot_sim.run(bound_final, shots=8192)
    counts      = job_final.result().get_counts()

    # Analyse counts
    cut_histogram = {}
    best_cut      = -1
    best_bs       = ""

    for bs, freq in counts.items():
        cv = _cut_value(bs, edges)
        cut_histogram[bs] = cv
        if cv > best_cut or (cv == best_cut and freq > counts.get(best_bs, 0)):
            best_cut = cv
            best_bs  = bs

    max_cut = _brute_force_max_cut(n_nodes, edges)

    _cache.clear()
    _cache.update({
        "best_cut_value":      int(best_cut),
        "max_possible_cut":    int(max_cut),
        "approximation_ratio": round(best_cut / max_cut, 6) if max_cut > 0 else 0.0,
        "best_bitstring":      best_bs,
        "cut_histogram":       counts_safe(counts),
        "n_iterations":        iteration_count[0],
        "optimal_params":      optimal_params,
    })

    # Return a trivial placeholder circuit so the pipeline can run Aer on it
    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    return dict(_cache)
