# PDF Summary V2

## Scope

V2 is implemented alongside document/service.py; the legacy file remains unchanged. The Streamlit PDF tab now routes through DocumentSummaryServiceV2, while the backend keeps the legacy service available for compatibility.

## Processing strategy

- PDF extraction retains physical page numbers and extracts selectable text in reading order.
- PyMuPDF table extraction is used where available. Extracted table cells are kept together as row-oriented text rather than discarded.
- Documents up to 24,000 extracted characters use one direct Qwen request.
- Larger documents are split into page-aware segments of about 20,000 characters. Map requests run with bounded concurrency (default 3), followed by one whole-document synthesis request.
- Map prompts extract a small set of facts rather than generating a full local essay. The synthesis prompt merges facts, removes repetition, attributes results to the correct study/group/time point, and chooses a document-appropriate structure.
- V2.1 uses a 2,000-token synthesis output ceiling (the direct-summary ceiling remains 2,600) and a shorter final-summary target. This is intended to reduce unnecessary generation, not to guarantee a fixed latency reduction.
- Final key-point page references are checked against pages that actually contain extracted content. Exact duplicate key points are removed.
- The result keeps the existing SummaryResult contract. The summary text uses Markdown headings; the Streamlit UI renders it as Markdown.

## Output structure

For research papers, the prompt prioritizes background/research question, methodology, dataset or experimental setup, main findings, contributions, and limitations when supported.

For lecture slides and course notes, it preserves the teaching sequence and explains the central concepts, definitions, processes, and examples instead of forcing a research-paper template.

Other documents receive headings that reflect their source structure. The target is 5-12 concise, non-redundant key points with physical PDF page references.

## Performance diagnostics

Use summarize_document_with_metrics() to receive the normal result plus:

- strategy: direct or parallel_map_reduce
- extraction_ms
- generation_wall_ms
- model_latency_ms_sum: sum of provider-reported latency for calls that actually ran
- model_wall_ms_sum: sum of wall-clock time spent inside each client call (may exceed generation_wall_ms when calls overlap)
- model_calls: actual number of calls invoked, including failed calls
- model_calls_planned: expected calls for the selected strategy
- model_call_details: per-call stage, status, wall time, reported latency, prompt/output character counts, token limit, and error code (no prompt text or secrets)
- model_output_chars_sum: total characters returned by model calls; this is a size diagnostic, not an exact token count
- chunk_count
- total_ms

For concurrent map calls, the sum of individual model latencies can exceed wall-clock generation time. Compare total_ms between V1 and V2 using the same PDF, model, output language, and environment before making performance claims.

## Run locally

From the repository root, in the existing mediassist environment:

    git fetch origin
    git switch --track origin/feature/pdf-summary-v2

Run the offline/unit tests:

    python -m unittest discover -s tests -p "test_document*.py" -v
    python -m unittest discover -s tests -p "test_backend_pdf_v2.py" -v

Run a real-model PDF test:

    python evaluation/test_pdf_summary_v2.py "D:\path\to\paper.pdf" --language zh-CN

The CLI reads the existing .env Qwen configuration and prints summary text, key points, extraction time, generation time, total latency, and a per-call breakdown for direct/map/synthesis requests, including prompt and output character counts. It does not save the uploaded PDF or summary to disk.

The default map concurrency is 3, based on the initial comparison of 1, 2, and 3 workers on one research-paper PDF. Treat this as a provisional default: provider load and API rate limits can change the result. For a controlled comparison, keep the same PDF, model, language, timeout, and environment, and run separately with `--workers 1`, `--workers 2`, and `--workers 3`. Compare total latency, generation wall time, per-map-call latency, output character counts, and any rate-limit/timeout errors.

## Current limitations

- OCR is not included. A fully scanned PDF with no selectable text returns PDF_NO_TEXT. If only some pages lack selectable text, the result warns that those image-only pages were not analyzed.
- Table extraction depends on the structure PyMuPDF can detect. Complex multi-page tables, charts, equations, and diagrams may still require visual/OCR processing.
- Page-number validation ensures references point to existing extracted pages; it does not prove that every generated statement is semantically entailed by the cited page. Research and medical summaries still need source review.
- The speed improvement must be measured on the user's actual OS slides and diabetes paper. API latency, rate limits, document length, and provider load affect end-to-end time.
