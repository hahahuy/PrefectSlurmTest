"""
handler_suppress.py — Surface Code d=3 vs d=5 Logical Error Rate Handler
=========================================================================
Location : src/SuppressQE/handler/handler_suppress.py
Deploy to: Quapp (quapp.cloud)

CIRCUIT
-------
Rotated surface code (memory-X) simulated with Stim + PyMatching.
Reproduces the core result of Google Quantum AI (Acharya et al., 2023,
Nature 614): does d=5 outperform d=3? Computes the error suppression
factor Λ = ε_L(d=3) / ε_L(d=5).

OPTION C ARCHITECTURE
---------------------
The full LER sweep runs locally inside processing() using Stim + PyMatching.
A 1-qubit placeholder circuit is returned to Quapp so the platform has
a valid QuantumCircuit to execute. post_processing() ignores the Quapp
result and returns the precomputed data from the module-level cache.

  processing()  → Stim sweep → stores in _cache → returns placeholder qc
  post_processing(job_result) → reads _cache → returns LER + Λ summary dict

NOISE MODEL (matches Stim's built-in depolarizing model)
---------------------------------------------------------
    after_clifford_depolarization = p
    after_reset_flip_probability  = p / 10
    before_measure_flip_probability = p / 10

This matches the probe_v5 confirmed Quapp backend configuration and the
Aer noise model in handler_qec.py for consistency.

INVOCATION PAYLOAD
------------------
Required:
    "p_values" : [0.001, 0.003, 0.005, 0.007, 0.01, 0.015, 0.02]

Optional:
    "distances"     : [3, 5]       — code distances to simulate (default [3, 5])
    "shots"         : 5000         — Stim shots per (d, p) point
    "rounds_factor" : 1            — rounds = rounds_factor * d  (default 1)
    "noiseless"     : true         — run p=0 baseline per distance (default true)

EXAMPLE PAYLOAD
---------------
{
    "p_values"    : [0.001, 0.003, 0.005, 0.007, 0.01, 0.015, 0.02],
    "distances"   : [3, 5],
    "shots"       : 5000,
    "noiseless"   : true
}

POST_PROCESSING OUTPUT (JSON tab)
----------------------------------
{
  "code"               : "rotated_surface_code_memory_x",
  "shots"              : 5000,
  "distances"          : [3, 5],
  "p_values"           : [0.001, ...],
  "ler"                : {
      "d3": [0.0004, 0.0026, ...],
      "d5": [0.0000, 0.0008, ...]
  },
  "lambda"             : 3.25,        // Λ at first below-threshold p where both d have LER > 0
  "lambda_at_p"        : 0.003,       // the p used for summary lambda
  "lambda_per_p"       : [null, 3.25, 1.09, 0.93, ...],  // Λ at each p (null if d_large LER=0)
  "p_threshold_approx" : 0.00604,     // interpolated crossover where d3 LER = d5 LER
  "noiseless"          : {
      "d3": {"ler": 0.0, "shots": 5000},
      "d5": {"ler": 0.0, "shots": 5000}
  },
  "interpretation"     : "Lambda=3.25 > 1 at p=0.003: d=5 outperforms d=3. Estimated threshold: p_th ≈ 0.0060."
}

DEPENDENCIES
------------
    stim, pymatching, qiskit, numpy
    (see requirements.txt)

REFERENCE
---------
    Acharya et al. (2023). Suppressing quantum errors by scaling a surface
    code logical qubit. Nature 614, 678-681.
    https://doi.org/10.1038/s41586-022-05434-1
"""

import numpy as np
import stim
import pymatching
from qiskit import QuantumCircuit

# ── Module-level cache: processing() writes, post_processing() reads ─────────
_cache = {}


# =============================================================================
# Quapp entry points
# =============================================================================

def processing(invocation_input):
    """
    Run Stim surface code LER sweep locally, cache results, return
    a 1-qubit placeholder circuit for Quapp to execute.
    """
    p_values      = invocation_input['p_values']
    distances     = invocation_input.get('distances', [3, 5])
    shots         = int(invocation_input.get('shots', 5000))
    rounds_factor = int(invocation_input.get('rounds_factor', 1))
    noiseless     = invocation_input.get('noiseless', True)

    # ── Noiseless baseline: p=0 → expect ler=0.0 per distance ────────────────
    noiseless_result = {}
    if noiseless:
        for d in distances:
            ler_val = _stim_logical_error_rate(d, 0.0, rounds_factor, shots)
            noiseless_result[f"d{d}"] = {
                "ler"  : float(round(ler_val, 8)),
                "shots": shots,
                "note" : f"p=0 noiseless, d={d} — expect ler=0.0",
            }

    # ── Noisy LER sweep ───────────────────────────────────────────────────────
    ler = {}
    for d in distances:
        rates = [
            float(round(_stim_logical_error_rate(d, float(p), rounds_factor, shots), 8))
            for p in p_values
        ]
        ler[f"d{d}"] = rates

    # ── Compute Λ = ε_L(d=d_min) / ε_L(d=d_max) per p ───────────────────────
    # Requires at least two distances; uses first (smallest) and last (largest)
    lambda_per_p   = []
    summary_lambda = None
    lambda_at_p    = None   # the p value used for summary_lambda
    p_threshold_approx = None

    if len(distances) >= 2:
        d_small = f"d{distances[0]}"
        d_large = f"d{distances[-1]}"
        p_list  = [float(p) for p in p_values]

        for i in range(len(p_list)):
            eps_small = ler[d_small][i]
            eps_large = ler[d_large][i]
            if eps_large > 0:
                lambda_per_p.append(float(round(eps_small / eps_large, 6)))
            else:
                lambda_per_p.append(None)  # d_large = 0 → well below threshold, Λ undefined

        # ── Summary Λ: use the first below-threshold p where both d have LER > 0
        # "Below threshold" means lambda_per_p[i] > 1 (larger code is better).
        # This avoids contaminating the summary with above-threshold points.
        for i, lam in enumerate(lambda_per_p):
            if lam is not None and lam > 1.0:
                summary_lambda = lam
                lambda_at_p    = p_list[i]
                break
        # Fallback: if no below-threshold point with both non-zero, use first non-None
        if summary_lambda is None:
            for i, lam in enumerate(lambda_per_p):
                if lam is not None:
                    summary_lambda = lam
                    lambda_at_p    = p_list[i]
                    break

        # ── Estimate p_threshold: interpolate where lambda_per_p crosses 1.0
        # Find first pair (i, i+1) where lambda goes from >1 to <1
        for i in range(len(lambda_per_p) - 1):
            l0 = lambda_per_p[i]
            l1 = lambda_per_p[i + 1]
            if l0 is not None and l1 is not None and l0 > 1.0 and l1 < 1.0:
                p0, p1 = p_list[i], p_list[i + 1]
                # Linear interpolation: find p where lambda = 1.0
                frac = (l0 - 1.0) / (l0 - l1)
                p_threshold_approx = float(round(p0 + frac * (p1 - p0), 6))
                break

    # ── Interpretation string ─────────────────────────────────────────────────
    if summary_lambda is not None and lambda_at_p is not None:
        if summary_lambda > 1.0:
            interp = (
                f"Lambda={summary_lambda:.3f} > 1 at p={lambda_at_p}: "
                f"d={distances[-1]} outperforms d={distances[0]} (below threshold — QEC is working)."
            )
            if p_threshold_approx is not None:
                interp += f" Estimated threshold: p_th ≈ {p_threshold_approx:.4f}."
        elif summary_lambda == 1.0:
            interp = f"Lambda={summary_lambda:.3f} = 1: at threshold."
        else:
            interp = (
                f"Lambda={summary_lambda:.3f} < 1: larger code is WORSE across all "
                f"sampled p values — consider using lower p_values to find below-threshold regime."
            )
    else:
        interp = "Lambda undefined (need at least 2 distances with non-zero LER)."

    # ── Store results in module-level cache ───────────────────────────────────
    _cache.clear()
    _cache['code']               = "rotated_surface_code_memory_x"
    _cache['shots']              = shots
    _cache['distances']          = distances
    _cache['p_values']           = [float(p) for p in p_values]
    _cache['rounds_factor']      = rounds_factor
    _cache['ler']                = ler
    _cache['lambda']             = summary_lambda
    _cache['lambda_at_p']        = lambda_at_p
    _cache['lambda_per_p']       = lambda_per_p
    _cache['p_threshold_approx'] = p_threshold_approx
    _cache['noiseless']          = noiseless_result if noiseless else None
    _cache['interpretation']     = interp

    # ── Return placeholder circuit (satisfies Quapp's QuantumCircuit contract)
    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    """
    job_result is the Quapp Result for the placeholder circuit — ignored.
    Returns the LER + Lambda data precomputed by processing().
    """
    return {
        "code"               : _cache.get("code", "rotated_surface_code_memory_x"),
        "shots"              : _cache.get("shots"),
        "distances"          : _cache.get("distances"),
        "p_values"           : _cache.get("p_values"),
        "ler"                : _cache.get("ler"),
        "lambda"             : _cache.get("lambda"),
        "lambda_at_p"        : _cache.get("lambda_at_p"),
        "lambda_per_p"       : _cache.get("lambda_per_p"),
        "p_threshold_approx" : _cache.get("p_threshold_approx"),
        "noiseless"          : _cache.get("noiseless"),
        "interpretation"     : _cache.get("interpretation"),
    }


# =============================================================================
# Stim surface code simulation
# =============================================================================

def _stim_logical_error_rate(distance, p, rounds_factor, shots):
    """
    Simulate the rotated surface code memory-X at code distance `distance`
    and physical error rate `p` using Stim + PyMatching MWPM decoder.

    Returns the logical error rate (fraction of shots with a logical failure).

    Parameters
    ----------
    distance     : int   — code distance (e.g. 3, 5, 7)
    p            : float — physical error rate; 0.0 for noiseless baseline
    rounds_factor: int   — rounds = rounds_factor * distance
    shots        : int   — number of Stim simulation shots

    Noise model applied:
        after_clifford_depolarization  = p
        after_reset_flip_probability   = p / 10
        before_measure_flip_probability = p / 10
    """
    rounds = rounds_factor * distance

    if p == 0.0:
        # Noiseless: no noise arguments → Stim runs perfect stabilizer circuit
        circuit = stim.Circuit.generated(
            "surface_code:rotated_memory_x",
            distance=distance,
            rounds=rounds,
        )
    else:
        circuit = stim.Circuit.generated(
            "surface_code:rotated_memory_x",
            distance=distance,
            rounds=rounds,
            after_clifford_depolarization=p,
            after_reset_flip_probability=p / 10,
            before_measure_flip_probability=p / 10,
        )

    # Build MWPM decoder from the detector error model
    dem     = circuit.detector_error_model(decompose_errors=True)
    decoder = pymatching.Matching.from_detector_error_model(dem)

    # Sample detection events and observable flips
    sampler                  = circuit.compile_detector_sampler()
    det_events, obs_flips    = sampler.sample(shots, separate_observables=True)

    # Decode: compare decoder predictions to actual observable flips
    predictions  = decoder.decode_batch(det_events)
    n_failures   = int(np.sum(predictions != obs_flips))

    return n_failures / shots
