OPENQASM 2.0;
include "qelib1.inc";

// SWAP test to compare two 1-qubit states
// q[0]=ancilla, q[1]=state A (|0>), q[2]=state B (|1>)
// P(ancilla=0) = 0.5 + 0.5*|<A|B>|^2
qreg q[3];
creg c[1];

// Prepare state B = |1>
x q[2];

// SWAP test circuit
h q[0];
// Fredkin/CSWAP decomposed: cx q[2],q[1]; ccx q[0],q[1],q[2]; cx q[2],q[1];
cx q[2], q[1];
ccx q[0], q[1], q[2];
cx q[2], q[1];
h q[0];

measure q[0] -> c[0];
