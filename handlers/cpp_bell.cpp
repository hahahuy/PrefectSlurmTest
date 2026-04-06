// cpp_bell.cpp
// Generates a Bell state (|00> + |11>)/sqrt(2) and prints QASM3 to stdout.
// Compiled with plain g++ — no CUDA-Q SDK required.
#include <iostream>
#include <string>

int main() {
    std::string qasm =
        "OPENQASM 3.0;\n"
        "include \"stdgates.inc\";\n"
        "\n"
        "qubit[2] q;\n"
        "bit[2] c;\n"
        "\n"
        "h q[0];\n"
        "cx q[0], q[1];\n"
        "\n"
        "c[0] = measure q[0];\n"
        "c[1] = measure q[1];\n";
    std::cout << qasm;
    return 0;
}
