"""
handler_qec.py — Steane [[7,1,3]] Logical Error Rate Handler
=============================================================
Location : src/QEC-dummy/handler/handler_qec.py
Deploy to: Quapp (quapp.cloud)

CIRCUIT
-------
Steane [[7,1,3]] CSS code.
Encodes |0_L>, measures X+Z syndrome stabilizers, applies classical
feedforward correction (c_if / if_test), decodes, measures logical qubit.

Corrects any single-qubit X, Z, or Y error.

OPTION C ARCHITECTURE
---------------------
The full LER sweep runs locally inside processing() using AerSimulator.
A 1-qubit placeholder circuit is returned to Quapp so the platform has
a valid QuantumCircuit to execute. post_processing() ignores the Quapp
result and returns the precomputed LER data from the module-level cache.

  processing()  → runs Aer sweep → stores in _cache → returns placeholder qc
  post_processing(job_result) → reads _cache → returns LER summary dict

INVOCATION PAYLOAD
------------------
Required:
    "p_values"   : [0.001, 0.005, 0.01, 0.03, 0.05, 0.1]  — physical error rates

Optional:
    "shots"      : 2048          — shots per (p, error_type) combination
    "error_types": ["X","Z","dep"] — noise channels to sweep; subset is valid
    "noiseless"  : true          — include a p=0 verification run (default true)

EXAMPLE PAYLOAD
---------------
{
    "p_values":    [0.001, 0.005, 0.01, 0.02, 0.05, 0.1],
    "shots":       2048,
    "error_types": ["dep"],
    "noiseless":   true
}

POST_PROCESSING OUTPUT (JSON tab)
----------------------------------
{
  "code"     : "steane_7_1_3",
  "shots"    : 2048,
  "ler"      : {
      "dep" : { "p": [0.001, ...], "ler": [0.002, ...] },
      "X"   : { "p": [...],        "ler": [...] },
      "Z"   : { "p": [...],        "ler": [...] }
  },
  "noiseless": {
      "ler"     : 0.0,
      "n_errors": 0,
      "shots"   : 2048,
      "note"    : "p=0 noiseless — expect ler=0.0"
  }
}

NOTES
-----
- error_type "X"  → bit-flip only noise on gates + readout
- error_type "Z"  → phase-flip only noise on gates + readout
- error_type "dep"→ full depolarizing noise on gates + readout (p/10)
- Readout error is always p/10 of the gate error rate
- Quapp target: Qiskit 1.3.2 | qiskit-aer 0.17.2
"""

import warnings
warnings.filterwarnings('ignore', category=DeprecationWarning)

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error, pauli_error

# ── Module-level cache: processing() writes, post_processing() reads ─────────
_cache = {}

# ── Steane [[7,1,3]] parity-check matrix (X and Z share the same H) ──────────
# Row i gives the qubit support for stabilizer g_i.
# Both X-type and Z-type stabilizers use this matrix (CSS construction).
_H = np.array([
    [1, 0, 1, 0, 1, 0, 1],   # g1: qubits 0,2,4,6
    [0, 1, 1, 0, 0, 1, 1],   # g2: qubits 1,2,5,6
    [0, 0, 0, 1, 1, 1, 1],   # g3: qubits 3,4,5,6
], dtype=int)

# syndrome int (MSB = g3) → qubit index to correct; 0 → no error
_SYNDROME_TABLE = {
    int("".join(str(_H[r, q]) for r in range(3)), 2): q for q in range(7)
}
_SYNDROME_TABLE[0] = -1   # 0b000 = no error

_STABILIZER_SUPPORTS = [[0, 2, 4, 6], [1, 2, 5, 6], [3, 4, 5, 6]]


# =============================================================================
# Quapp entry points
# =============================================================================

def processing(invocation_input):
    """
    Build LER sweep locally with AerSimulator, cache results, return
    a 1-qubit placeholder circuit for Quapp to execute.
    """
    p_values    = invocation_input['p_values']
    shots       = int(invocation_input.get('shots', 2048))
    error_types = invocation_input.get('error_types', ['X', 'Z', 'dep'])
    noiseless   = invocation_input.get('noiseless', True)

    qc = _build_ler_circuit()

    # ── Noiseless verification (p=0, AerSimulator with no noise model) ───────
    noiseless_result = None
    if noiseless:
        backend_clean  = AerSimulator()
        tc             = transpile(qc, backend=backend_clean, optimization_level=1)
        counts_clean   = backend_clean.run(tc, shots=shots).result().get_counts()
        n_err, total   = _count_logical_errors(counts_clean)
        noiseless_result = {
            "ler"     : float(round(n_err / max(total, 1), 8)),
            "n_errors": int(n_err),
            "shots"   : int(total),
            "note"    : "p=0 noiseless — expect ler=0.0",
        }

    # ── Noisy LER sweep over (error_type, p) ─────────────────────────────────
    ler = {}
    for et in error_types:
        rates = []
        for p in p_values:
            nm        = _build_noise_model(float(p), et)
            backend   = AerSimulator(noise_model=nm)
            tc        = transpile(qc, backend=backend, optimization_level=1)
            counts    = backend.run(tc, shots=shots).result().get_counts()
            n_err, total = _count_logical_errors(counts)
            rates.append(float(round(n_err / max(total, 1), 8)))
        ler[et] = {"p": [float(p) for p in p_values], "ler": rates}

    # ── Store results in module-level cache ───────────────────────────────────
    _cache.clear()
    _cache['code']        = "steane_7_1_3"
    _cache['shots']       = shots
    _cache['error_types'] = error_types
    _cache['ler']         = ler
    _cache['noiseless']   = noiseless_result

    # ── Return placeholder circuit (satisfies Quapp's QuantumCircuit contract)
    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    """
    job_result is the Quapp Result for the placeholder circuit — ignored.
    Returns the LER data precomputed by processing().
    """
    return {
        "code"     : _cache.get("code", "steane_7_1_3"),
        "shots"    : _cache.get("shots"),
        "ler"      : _cache.get("ler"),
        "noiseless": _cache.get("noiseless"),
    }


# =============================================================================
# Circuit construction — Steane [[7,1,3]]
# =============================================================================

def _build_ler_circuit():
    """
    Full Steane [[7,1,3]] LER circuit:
      encode |0_L>  →  measure X+Z syndromes  →  c_if correction  →  decode  →  measure logq

    Register layout:
      data[7]  — 7 physical data qubits
      anc_x[3] — ancillas for Z-stabilizer measurement (detect X errors)
      anc_z[3] — ancillas for X-stabilizer measurement (detect Z errors)
      x_syn[3] — classical bits: Z-stabilizer outcomes
      z_syn[3] — classical bits: X-stabilizer outcomes
      logq[1]  — classical bit: decoded logical qubit measurement

    Bitstring from get_counts(): "logq  z_syn  x_syn" (space-separated, MSB left)
    Logical error = logq bit reads 1 after decoding.
    """
    data  = QuantumRegister(7, 'data')
    anc_x = QuantumRegister(3, 'anc_x')
    anc_z = QuantumRegister(3, 'anc_z')
    x_syn = ClassicalRegister(3, 'x_syn')   # Z-stab results → X-error syndromes
    z_syn = ClassicalRegister(3, 'z_syn')   # X-stab results → Z-error syndromes
    logq  = ClassicalRegister(1, 'logq')

    qc = QuantumCircuit(data, anc_x, anc_z, x_syn, z_syn, logq)

    _encode(qc, data)
    _measure_z_stabilizers(qc, data, anc_x, x_syn)   # detect X errors
    _measure_x_stabilizers(qc, data, anc_z, z_syn)   # detect Z errors

    # Classical feedforward: X correction on qubit identified by x_syn
    for syn_val, qubit in _SYNDROME_TABLE.items():
        if syn_val > 0:
            with qc.if_test((x_syn, syn_val)):
                qc.x(data[qubit])

    # Classical feedforward: Z correction on qubit identified by z_syn
    for syn_val, qubit in _SYNDROME_TABLE.items():
        if syn_val > 0:
            with qc.if_test((z_syn, syn_val)):
                qc.z(data[qubit])

    _decode(qc, data)
    qc.measure(data[0], logq[0])
    return qc


def _encode(qc, data):
    """CSS encoding of |0_L> for [[7,1,3]] Steane code."""
    for q in [0, 1, 3]:
        qc.h(data[q])
    qc.cx(data[0], data[2]); qc.cx(data[0], data[4]); qc.cx(data[0], data[6])
    qc.cx(data[1], data[2]); qc.cx(data[1], data[5]); qc.cx(data[1], data[6])
    qc.cx(data[3], data[4]); qc.cx(data[3], data[5]); qc.cx(data[3], data[6])


def _decode(qc, data):
    """Reverse encoding: undo CNOTs (reversed order) then undo Hadamards."""
    qc.cx(data[3], data[6]); qc.cx(data[3], data[5]); qc.cx(data[3], data[4])
    qc.cx(data[1], data[6]); qc.cx(data[1], data[5]); qc.cx(data[1], data[2])
    qc.cx(data[0], data[6]); qc.cx(data[0], data[4]); qc.cx(data[0], data[2])
    for q in [0, 1, 3]:
        qc.h(data[q])


def _measure_z_stabilizers(qc, data, anc, clbits):
    """
    Z-stabilizer measurement detects X errors.
    Circuit: H → CNOT(data[q] → anc) → H → measure
    """
    for i, support in enumerate(_STABILIZER_SUPPORTS):
        qc.h(anc[i])
        for q in support:
            qc.cx(data[q], anc[i])
        qc.h(anc[i])
        qc.measure(anc[i], clbits[i])


def _measure_x_stabilizers(qc, data, anc, clbits):
    """
    X-stabilizer measurement detects Z errors.
    Circuit: H → CNOT(anc → data[q]) → H → measure
    """
    for i, support in enumerate(_STABILIZER_SUPPORTS):
        qc.h(anc[i])
        for q in support:
            qc.cx(anc[i], data[q])
        qc.h(anc[i])
        qc.measure(anc[i], clbits[i])


# =============================================================================
# Helpers
# =============================================================================

def _count_logical_errors(counts):
    """
    Parse get_counts() output for the Steane circuit.
    Supports both space-separated ("logq z_syn x_syn") and compact ("0010110") formats.
    Logical error = logq bit (leftmost register) reads 1.
    Returns (n_logical_errors, total_shots).
    """
    n_error = 0
    total   = 0
    for bitstring, count in counts.items():
        parts = bitstring.split(' ')
        # Space-separated: "0 010 110" → parts[0] is the logq register (1 bit)
        # Compact: "0010110" → single token, logq is the leftmost character
        logq = int(parts[0]) if len(parts) > 1 else int(bitstring[0])
        if logq == 1:
            n_error += count
        total += count
    return n_error, total


def _build_noise_model(p, error_type):
    """
    Qiskit Aer NoiseModel for a given physical error rate p and channel type.

    error_type:
        'X'   — Pauli X (bit-flip) only on all gates + readout p/10
        'Z'   — Pauli Z (phase-flip) only on all gates + readout p/10
        'dep' — Full depolarizing on all gates + readout p/10
    """
    nm = NoiseModel()

    if error_type == 'X':
        err1 = pauli_error([('X', p), ('I', 1 - p)])
        err2 = pauli_error([('XX', p), ('II', 1 - p)])
    elif error_type == 'Z':
        err1 = pauli_error([('Z', p), ('I', 1 - p)])
        err2 = pauli_error([('ZZ', p), ('II', 1 - p)])
    else:  # 'dep' — full depolarizing
        err1 = depolarizing_error(p, 1)
        err2 = depolarizing_error(p, 2)

    nm.add_all_qubit_quantum_error(err1, ['h', 'x', 'y', 'z'])
    nm.add_all_qubit_quantum_error(err2, ['cx'])
    nm.add_all_qubit_readout_error([[1 - p / 10, p / 10], [p / 10, 1 - p / 10]])
    return nm
