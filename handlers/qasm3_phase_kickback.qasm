OPENQASM 3.0;
include "stdgates.inc";

// Phase kickback demo: ancilla in |-> kicks phase onto control
qubit[2] q;
bit[2] c;

// Prepare ancilla in |->
x q[1];
h q[1];

// Control qubit in |+>
h q[0];

// CNOT — phase kicks back to control
cx q[0], q[1];

// Measure control in X basis
h q[0];

c[0] = measure q[0];
c[1] = measure q[1];
