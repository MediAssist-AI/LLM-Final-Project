# MediAssist AI

**Evidence-Grounded Healthcare Information Assistant for Type 2 Diabetes Education**

MediAssist AI is a university LLM final project that aims to help users understand general healthcare information and patient education documents through a curated medical knowledge base and retrieval-augmented generation (RAG).

> **Project status** · The Streamlit prototype includes Q&A with citations, evidence tools, session-scoped chat history, cancellation and PDF Summary V2. The no-key showcase has a dedicated entry point. Live Qwen and BGE-M3 integration and formal evaluation still need sign-off.
> **Medical disclaimer:** This educational prototype does not provide medical diagnosis, prescriptions, individualized treatment decisions, or emergency medical care. It is not a substitute for qualified healthcare professionals.

## Features and next steps

- Evidence-grounded medical knowledge Q&A focused on type 2 diabetes education.
- PDF upload and structured summarization with page-level references.
- Traceable source citations and insufficient-evidence responses.
- Safety boundaries and privacy-conscious document handling.
- Baseline versus RAG evaluation using a shared model and fixed test set.
- Optional agent and tool-calling capabilities after the core application is stable.

## Technology stack

| Component | Planned technology |
|---|---|
| Language | Python |
| LLM | Qwen Instruct |
| Knowledge augmentation | RAG |
| Embeddings | BGE-M3 |
| Vector search | FAISS |
| PDF processing | PyMuPDF |
| Web application | Streamlit |

Exact model ID, service configuration and dependency versions will be recorded after environment validation.

## Architecture

```mermaid
flowchart TD
    U[User] --> UI[Streamlit Interface]
    UI --> B[Application Backend]
    B --> R[RAG Service]
    B --> D[Document Summary Service]
    R --> K[BGE-M3 and FAISS Knowledge Base]
    K --> R
    R --> M[Shared Qwen Client]
    D --> M
    R --> C[Evidence and Safety Checks]
    D --> C
    C --> UI
```

## Repository structure

```text
app/          # Web interface, backend and shared model client
cloud/        # Community Cloud demo entry point and lightweight dependencies
rag/          # Medical knowledge base, retrieval, prompt and Q&A
document/    # Uploaded PDF parsing and summarization
shared/       # Common data contracts
evaluation/   # Test sets, comparison experiments and metrics
tests/        # Unit, contract and integration tests
docs/         # Technical specifications
```

See [Interface Specification](docs/INTERFACE_SPEC.md) for the proposed module boundaries, data schemas, function signatures and integration rules. Confirm the specification before implementing dependent modules.

## Development workflow

1. Confirm the shared interface specification and validate the Qwen service.
2. Develop the RAG core and application modules in parallel using mocks.
3. Integrate the real model service, retrieval index and application.
4. Evaluate answer quality, retrieval, citations, safety and latency.
5. Prepare the final demo, report, slides and reproducible setup instructions.

Use `phase3b-3c-integration` as the shared development base. Deployment and demo work goes to `feature/deployment-demo` and is reviewed through a pull request. Agree on shared interface changes before merging.

## Run the demo

Use Python 3.11 in a new virtual environment. The [deployment guide](docs/DEPLOYMENT.md) includes copyable PowerShell commands and the browser checks.

```sh
python -m pip install -r cloud/requirements.txt
python -m streamlit run cloud/streamlit_app.py --server.address 127.0.0.1
```

Open [the local demo](http://127.0.0.1:8501). Q&A and evidence use a fictional source. The PDF tab extracts text and shows the physical source pages. The demo needs no model credentials.

For online hosting, follow the [Streamlit Community Cloud guide](docs/STREAMLIT_CLOUD.md). For the presentation, see the [demo runbook and sample materials](docs/DEMO_RUNBOOK.md). The full RAG and model runtime uses the root dependency file and the separate setup in the [deployment guide](docs/DEPLOYMENT.md). See the [application integration guide](docs/APP_BACKEND.md) for service interfaces and configuration.

## Data and safety

Use curated public healthcare education materials and synthetic demonstration PDFs. Verify sources, dates, reuse permissions and page mappings before indexing. Do not commit API keys, identifiable patient records, uploaded files, model weights or generated indexes. Uploaded documents must not automatically enter the shared medical knowledge base.

## Evaluation

The planned answer-level evaluation compares the same base LLM with and without retrieval augmentation. It will measure answer accuracy, citation support, unsupported claims, insufficient-evidence handling and response latency. Document summarization will be evaluated separately.

A technical retrieval-only benchmark is available at [evaluation/README.md](evaluation/README.md). Run it from the repository root with:

```sh
python -m evaluation.evaluate_retrieval --index-dir data/index --top-k 5
```

It reports Recall@K, Hit Rate@K, MRR@K, threshold/abstention behaviour and retrieval latency. The current 26-case query set is provisional and its source labels require review. The pilot corpus metadata currently marks source review as pending; retrieval metrics must not be described as clinical validation or medical accuracy. This retrieval benchmark does not call Qwen.
