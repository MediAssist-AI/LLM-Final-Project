# MediAssist AI

**Evidence-Grounded Healthcare Information Assistant for Type 2 Diabetes Education**

MediAssist AI is a university LLM final project that aims to help users understand general healthcare information and patient education documents through a curated medical knowledge base and retrieval-augmented generation (RAG).

> **Project status (app-backend):** The application branch includes a Streamlit UI, an injectable RAG interface, a shared Qwen client and PDF summarization. The live model and medical index still require team integration.
> **Medical disclaimer:** This educational prototype does not provide medical diagnosis, prescriptions, individualized treatment decisions, or emergency medical care. It is not a substitute for qualified healthcare professionals.

## Planned features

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

## Planned repository structure

```text
app/          # Web interface, backend, shared model client
rag/          # Medical knowledge base, retrieval, prompt and Q&A
document/    # Uploaded PDF parsing and summarization
agent/        # Optional tools and agent workflows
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

Use `main` for the stable version, `rag-core` for RAG development and `app-backend` for application development. Changes to shared interfaces must be agreed before merging.

## Setup and usage

From the repository root, install the application dependencies and start the UI:

```sh
python -m pip install -r requirements.txt
python -m streamlit run app/frontend.py --server.address 127.0.0.1
```

The UI listens on `127.0.0.1:8501`. Open `/?demo=1` for offline synthetic Q&A and page-cited PDF excerpts. Configure the Qwen service using `.env.example` for PDF summaries. See the [app-backend integration guide](docs/APP_BACKEND.md) for ports, the five service interfaces, test commands and real RAG integration.

To host the no-key demo on Streamlit Community Cloud, use `cloud/streamlit_app.py`. Follow the [Community Cloud guide](docs/STREAMLIT_CLOUD.md) for repository settings and a demo checklist.

See [V2 application deployment and demo](docs/DEPLOYMENT.md) for the interactive demo, GitHub Pages, QR code and recorded walkthrough. Feng Liang maintains the existing shared Qwen client. The app team maintains orchestration, document processing, tools and application hosting.

## Data and safety

Use curated public healthcare education materials and synthetic demonstration PDFs. Verify sources, dates, reuse permissions and page mappings before indexing. Do not commit API keys, identifiable patient records, uploaded files, model weights or generated indexes. Uploaded documents must not automatically enter the shared medical knowledge base.

## Evaluation

The planned answer-level evaluation compares the same base LLM with and without retrieval augmentation. It will measure answer accuracy, citation support, unsupported claims, insufficient-evidence handling and response latency. Document summarization will be evaluated separately.

A technical retrieval-only benchmark is available at [evaluation/README.md](evaluation/README.md). Run it from the repository root with:

```sh
python -m evaluation.evaluate_retrieval --index-dir data/index --top-k 5
```

It reports Recall@K, Hit Rate@K, MRR@K, threshold/abstention behaviour and retrieval latency. The current 26-case query set is provisional and its source labels require review. The pilot corpus metadata currently marks source review as pending; retrieval metrics must not be described as clinical validation or medical accuracy. This retrieval benchmark does not call Qwen.
