OPENQASM 2.0;
include "qelib1.inc";

// Bernstein-Vazirani: find hidden string s=101 (5 bits, secret = 101)
// n=3 query qubits + 1 ancilla
qreg q[4];
creg c[3];

// Prepare ancilla in |->
x q[3];
h q[3];

// Hadamard on query qubits
h q[0];
h q[1];
h q[2];

// Oracle for s=101: CNOT on q[0] and q[2] (bit positions of 1s)
cx q[0], q[3];
cx q[2], q[3];

// Hadamard again
h q[0];
h q[1];
h q[2];

// Measure — should always give 101
measure q[0] -> c[0];
measure q[1] -> c[1];
measure q[2] -> c[2];
