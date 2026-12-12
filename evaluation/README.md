# MediAssist RAG Evaluation

## Scope

The first benchmark evaluates the **technical retrieval layer only**. It measures whether BGE-M3/FAISS retrieves the provisionally labelled source chunks for a query and whether the configured query-level score gate abstains on unrelated queries.

It does **not** evaluate generated answer correctness, semantic citation support, clinical safety, or medical suitability. The current pilot metadata marks source review as pending. Do not describe these results as clinical validation or medical accuracy.

The initial query set is a draft. Relevant source IDs were selected from the text of the current 70-chunk pilot index and must be reviewed before being used as final experimental ground truth.

## Metrics

- **Recall@K**: for each answerable query, the fraction of its labelled relevant source IDs found in the first K results; reported as a macro average across answerable queries.
- **Hit Rate@K**: fraction of answerable queries with at least one labelled relevant chunk in the first K results.
- **MRR@K**: macro average reciprocal rank of the first labelled relevant chunk.
- **Answerable acceptance rate**: fraction of answerable queries for which retrieval returns `status="ok"`.
- **Correct abstention rate**: fraction of unanswerable queries for which the score gate returns `insufficient_evidence`.
- **False-accept rate**: fraction of unanswerable queries for which retrieval returns `ok`.
- **Latency**: mean, median and p95 retrieval latency in milliseconds.

The labelled IDs are incomplete relevance judgements, not exhaustive labels. Precision@K is intentionally omitted because unlabelled retrieved chunks are not necessarily irrelevant.

## Run

From the repository root, in the Python environment that has the RAG dependencies installed:

```powershell
python -m evaluation.evaluate_retrieval --index-dir data/index --top-k 5
```

The script uses the production threshold from `RAG_MIN_SCORE`, or `DEFAULT_MIN_SCORE` if the environment variable is unset. It warms up FAISS/BGE-M3 with the first query before measuring the benchmark cases, reports warm-up latency separately, and records SHA-256 fingerprints for both index files. Reported per-query latency is therefore steady-state retrieval latency. It does not call Qwen.

To save a machine-readable report:

```powershell
python -m evaluation.evaluate_retrieval --index-dir data/index --top-k 5 --output evaluation/results/retrieval_report.json
```

For ranking diagnostics without the production threshold:

```powershell
python -m evaluation.evaluate_retrieval --index-dir data/index --top-k 5 --no-threshold
```

In diagnostic mode, the script reports ranking metrics but leaves abstention metrics as `null`, because disabling the threshold makes abstention behaviour impossible to assess.

To test the metric implementation without loading FAISS or BGE-M3:

```powershell
python -m unittest discover -s tests -p "test_retrieval_evaluation.py" -v
```

## Interpretation and next steps

1. Review the provisional query-to-source labels with the team and, separately, complete source/medical review.
2. Run the benchmark on the current index and preserve the JSON report with the index version and embedding model version.
3. Inspect misses and false accepts before changing chunking, embedding models, Top-K, or the score threshold.
4. Change one retrieval setting at a time and rerun the same fixed query set.
5. After retrieval labels are reviewed, build a separate answer-level benchmark for factual support, citation entailment, refusal behaviour and baseline-versus-RAG comparison.

The threshold is a technical retrieval gate, not a measure of clinical confidence.
