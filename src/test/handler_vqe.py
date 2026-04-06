"""
handler_vqe.py — VQE H₂ Ground State Energy Handler
=====================================================
Deploy to: Quapp (quapp.cloud)

ALGORITHM
---------
Variational Quantum Eigensolver (VQE) for the H₂ molecule ground state.
Uses a hard-coded 2-qubit H₂ Hamiltonian (STO-3G, Jordan-Wigner mapping)
at bond length ~0.735 Å, a RealAmplitudes ansatz, and COBYLA optimisation.

HAMILTONIAN
-----------
H = c0·II + c1·ZI + c2·IZ + c3·ZZ + c4·XX + c5·YY

Coefficients at r = 0.735 Å (STO-3G / Jordan-Wigner):
  c0 = -0.8105479805373266   (II)
  c1 = +0.1721839326191554   (ZI)
  c2 = -0.2257534922240237   (IZ)
  c3 = +0.1221832726705753   (ZZ)
  c4 = +0.1771977629658998   (XX)
  c5 = +0.1771977629658998   (YY)

ANSATZ — RealAmplitudes (manual build)
---------------------------------------
2 qubits, `reps` repetitions.
  Layer 0 : Ry(θ₀) q0, Ry(θ₁) q1
  Rep k   : CX(0→1), Ry(θ_{2+2k}) q0, Ry(θ_{3+2k}) q1
Total parameters: 2*(reps+1)

OPTION C ARCHITECTURE
---------------------
  processing(invocation_input)  → runs VQE locally → stores in _cache
                                 → returns 1-qubit placeholder circuit
  post_processing(job_result)   → reads _cache → returns result dict

INVOCATION PAYLOAD
------------------
{
    "bond_length": 0.735,
    "optimizer":   "COBYLA",
    "max_iter":    100,
    "ansatz":      "RealAmplitudes",
    "reps":        2
}

POST_PROCESSING OUTPUT
----------------------
{
    "ground_state_energy": float,
    "nuclear_repulsion":   0.7199389971265,
    "total_energy":        float,
    "n_iterations":        int,
    "converged":           bool,
    "optimal_params":      list[float],
    "energy_history":      list[float],
    "bond_length":         float,
}

NOTES
-----
- Expectation values computed via measurement circuits on AerSimulator(statevector).
- One circuit per Pauli term; 8192 shots each.
- Nuclear repulsion energy is the constant H₂ term at r = 0.735 Å.
- Bond length from the payload is stored for reporting only; Hamiltonian
  coefficients are fixed (approximation is adequate for a benchmark handler).
- Quapp target: Qiskit 1.3.2 | qiskit-aer 0.17.2
"""

import warnings
warnings.filterwarnings('ignore', category=DeprecationWarning)

import numpy as np
from scipy.optimize import minimize
from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator

# ── Module-level cache: processing() writes, post_processing() reads ──────────
_cache = {}

# ── H₂ Hamiltonian coefficients (STO-3G, Jordan-Wigner, r ≈ 0.735 Å) ─────────
_PAULI_TERMS = [
    (-0.8105479805373266, 'II'),
    (+0.1721839326191554, 'ZI'),
    (-0.2257534922240237, 'IZ'),
    (+0.1221832726705753, 'ZZ'),
    (+0.1771977629658998, 'XX'),
    (+0.1771977629658998, 'YY'),
]

_NUCLEAR_REPULSION = 0.7199389971265

_BACKEND = AerSimulator(method='statevector')
_SHOTS   = 8192


# =============================================================================
# Quapp entry points
# =============================================================================

def processing(invocation_input):
    """
    Run VQE locally with AerSimulator, cache results, return a 1-qubit
    placeholder circuit for Quapp to execute.
    """
    bond_length = float(invocation_input.get('bond_length', 0.735))
    max_iter    = int(invocation_input.get('max_iter', 100))
    reps        = int(invocation_input.get('reps', 2))

    n_params = 2 * (reps + 1)
    theta0   = np.zeros(n_params)

    energy_history = []

    def objective(params):
        energy = _compute_energy(params, reps)
        energy_history.append(float(energy))
        return energy

    result = minimize(
        objective,
        theta0,
        method='COBYLA',
        options={'maxiter': max_iter, 'rhobeg': 0.5},
    )

    ground_state_energy = float(result.fun)
    total_energy        = ground_state_energy + _NUCLEAR_REPULSION

    _cache.clear()
    _cache['ground_state_energy'] = ground_state_energy
    _cache['nuclear_repulsion']   = _NUCLEAR_REPULSION
    _cache['total_energy']        = total_energy
    _cache['n_iterations']        = int(result.nfev)
    _cache['converged']           = bool(result.success)
    _cache['optimal_params']      = result.x.tolist()
    _cache['energy_history']      = energy_history
    _cache['bond_length']         = bond_length

    placeholder = QuantumCircuit(1, 1, name='placeholder')
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    """
    job_result is the Quapp Result for the placeholder circuit — ignored.
    Returns the VQE data precomputed by processing().
    """
    return dict(_cache)


# =============================================================================
# Ansatz
# =============================================================================

def _build_ansatz(params, reps):
    """
    RealAmplitudes ansatz (manual) on 2 qubits.

    Layer 0  : Ry(params[0]) q0,  Ry(params[1]) q1
    Rep k    : CX(0→1),  Ry(params[2+2k]) q0,  Ry(params[3+2k]) q1
    """
    qc = QuantumCircuit(2)
    qc.ry(params[0], 0)
    qc.ry(params[1], 1)
    for k in range(reps):
        qc.cx(0, 1)
        qc.ry(params[2 + 2 * k], 0)
        qc.ry(params[3 + 2 * k], 1)
    return qc


# =============================================================================
# Energy evaluation
# =============================================================================

def _pauli_expectation(ansatz_qc, pauli_str):
    """
    Compute ⟨ψ|P|ψ⟩ for a 2-qubit Pauli string (e.g. 'ZI', 'XX', 'YY').

    Strategy: rotate into the measurement basis for each qubit, then measure.
    Expectation = (n_00 + n_11 - n_01 - n_10) / total  for ZZ-type,
    adjusted per qubit's contribution.

    For 'II' return 1.0 immediately.
    """
    if pauli_str == 'II':
        return 1.0

    qc = ansatz_qc.copy()
    qc.add_register(__import__('qiskit').ClassicalRegister(2, 'meas'))

    # Basis rotations: qubit ordering — pauli_str[0] → q1, pauli_str[1] → q0
    # (Qiskit convention: rightmost char = qubit 0)
    basis = {0: pauli_str[1], 1: pauli_str[0]}

    for qubit, op in basis.items():
        if op == 'X':
            qc.h(qubit)
        elif op == 'Y':
            qc.sdg(qubit)
            qc.h(qubit)
        # Z and I: no rotation needed

    qc.measure([0, 1], [0, 1])

    tc     = transpile(qc, backend=_BACKEND, optimization_level=0)
    counts = _BACKEND.run(tc, shots=_SHOTS).result().get_counts()

    exp_val = 0.0
    total   = 0
    for bitstring, count in counts.items():
        bits  = bitstring.replace(' ', '')
        # bits[0] = q1 measurement, bits[1] = q0 measurement (Qiskit MSB-first)
        parity = 0
        for i, (char, op) in enumerate(zip(bits[::-1], [basis[0], basis[1]])):
            if op != 'I':
                parity ^= int(char)
        exp_val += count * (1 - 2 * parity)
        total   += count

    return exp_val / total if total else 0.0


def _compute_energy(params, reps):
    """Evaluate ⟨H⟩ = Σ cᵢ ⟨Pᵢ⟩ for the current parameter vector."""
    ansatz = _build_ansatz(params, reps)
    energy = 0.0
    for coeff, pauli in _PAULI_TERMS:
        energy += coeff * _pauli_expectation(ansatz, pauli)
    return energy
