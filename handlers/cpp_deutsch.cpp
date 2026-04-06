// cpp_deutsch.cpp
// Deutsch-Jozsa circuit for f(x) = x (balanced, 1-qubit).
// Prints QASM3 to stdout. Compiled with plain g++.
#include <iostream>
#include <string>

int main() {
    // f is balanced (CNOT oracle): should always measure q[0] = |1>
    std::string qasm =
        "OPENQASM 3.0;\n"
        "include \"stdgates.inc\";\n"
        "\n"
        "// Deutsch algorithm: f(x) = x (balanced)\n"
        "// q[0] = query, q[1] = ancilla\n"
        "qubit[2] q;\n"
        "bit[1] c;\n"
        "\n"
        "// Prepare ancilla in |1>\n"
        "x q[1];\n"
        "\n"
        "// Hadamard both\n"
        "h q[0];\n"
        "h q[1];\n"
        "\n"
        "// Oracle for f(x) = x: CNOT(q[0], q[1])\n"
        "cx q[0], q[1];\n"
        "\n"
        "// Final Hadamard on query\n"
        "h q[0];\n"
        "\n"
        "c[0] = measure q[0];\n";
    std::cout << qasm;
    return 0;
}
