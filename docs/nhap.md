The core challenge with multi-language support isn't just "accept more file types." It's that Python, C++, and Rust have fundamentally different compilation models, runtime environments, dependency graphs, and how they interface with quantum SDKs (Qiskit, Cirq, OpenQASM, Q#, etc.). The redesign has to absorb that complexity *before* the P-E-A-F pipeline sees it. Let me draw this in two diagrams — first the redesigned full architecture, then a zoom-in on the critical new layer: the Language Ingestion Pipeline.The key insight is that there are now two genuinely new layers compared to your original design. The Language Ingestion Pipeline absorbs all the per-language complexity so P-E-A-F never has to know what language it's dealing with. The Resource Broker sits between Prefect and execution backends to route intelligently. Let's zoom into the ingestion pipeline since that's the hardest part.Đây là phân tích chi tiết từng quyết định thiết kế.

{First diagram}[fullarchitecture.png]

{Second diagram}[ingestion-pipeline.png]

---

## Tại sao cần Language Ingestion Pipeline riêng biệt

Vấn đề cốt lõi là: Python, C++, Rust, Q# có compilation model hoàn toàn khác nhau. Python là interpreted với dynamic import, C++ cần compiler toolchain, Rust cần cargo với feature flags, Q# cần .NET runtime. Nếu để P-E-A-F phải handle hết thì bước Prepare của Rust backend sẽ trở thành một mớ if-else khổng lồ, không thể maintain được.

Giải pháp là normalize mọi thứ về một Intermediate Representation trước khi vào P-E-A-F. QIR (Quantum Intermediate Representation của Microsoft, dựa trên LLVM IR) là lựa chọn tốt nhất hiện tại vì nó language-agnostic và có toolchain để convert từ Q#, Qiskit, và OpenQASM 3. Khi đó bước Execute trong P-E-A-F chỉ nhìn thấy QIR, không quan tâm code gốc là gì.

## OCI container per language là bắt buộc, không phải optional

Đây không chỉ là vấn đề security mà còn là vấn đề reproducibility. Mỗi Python job có thể cần version Qiskit khác nhau, mỗi Rust job có thể có feature flags khác nhau. Nếu chạy bare metal thì dependency conflict là thảm họa. Container image được build một lần per (language, SDK version) và cache lại — việc build lần sau chỉ mất vài giây nếu base image đã có.

## Circuit metadata extraction là nền tảng của resource broker

Đây là điểm quan trọng nhất về lâu dài. Để resource broker có thể route thông minh, nó cần biết: bao nhiêu qubit, gate depth là bao nhiêu, topology kết nối là gì, T-gate count (đắt với fault-tolerant QEC), và error budget cần bao nhiêu. Nếu không extract được metadata này ở bước Ingestion thì resource broker chỉ có thể route ngẫu nhiên hoặc theo config cứng của user — mất đi giá trị cốt lõi của platform.

## Lộ trình scaling

Trước mắt, mỗi language có một Prefect worker pool riêng với image tương ứng. Về sau, khi số lượng job tăng, bước Sandbox Build có thể parallel hóa — nhiều job cùng compile trong cùng một wave trước khi được schedule. Bước IR normalization thì stateless hoàn toàn, scale horizontally không vấn đề. Bottleneck thật sự sẽ là metadata extraction cho các circuit lớn (circuit với hàng nghìn gate cần tensor network analysis), và đây là chỗ bạn muốn có dedicated compute riêng cho preprocessing.

Bạn muốn đào sâu vào phần nào tiếp theo — cách implement QIR pipeline cụ thể, hay resource broker routing logic?