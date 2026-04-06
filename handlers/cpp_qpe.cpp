// cpp_qpe.cpp
// 2-qubit QPE for T-gate (phase = pi/4 = 1/8 turn).
// Uses cp gate (in stdgates.inc) instead of ct/cs.
// Prints QASM3 to stdout. Compiled with plain g++.
#include <iostream>
#include <string>

int main() {
    std::string qasm =
        "OPENQASM 3.0;\n"
        "include \"stdgates.inc\";\n"
        "\n"
        "qubit[3] q;\n"
        "bit[2] c;\n"
        "\n"
        "x q[2];\n"
        "\n"
        "h q[0];\n"
        "h q[1];\n"
        "\n"
        "cp(pi/4) q[1], q[2];\n"
        "\n"
        "cp(pi/2) q[0], q[2];\n"
        "\n"
        "h q[1];\n"
        "cp(-pi/2) q[0], q[1];\n"
        "h q[0];\n"
        "swap q[0], q[1];\n"
        "\n"
        "c[0] = measure q[0];\n"
        "c[1] = measure q[1];\n";
    std::cout << qasm;
    return 0;
}
