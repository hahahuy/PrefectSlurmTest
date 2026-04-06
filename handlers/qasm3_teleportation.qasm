OPENQASM 3.0;
include "stdgates.inc";

// Quantum teleportation circuit
// Qubits: q[0]=message, q[1]=alice, q[2]=bob
qubit[3] q;
bit[3] c;

// Prepare message qubit in |+>
h q[0];

// Create Bell pair between alice and bob
h q[1];
cx q[1], q[2];

// Alice's Bell measurement
cx q[0], q[1];
h q[0];
c[0] = measure q[0];
c[1] = measure q[1];

// Bob applies corrections (classically controlled)
if (c[1]) x q[2];
if (c[0]) z q[2];

c[2] = measure q[2];
