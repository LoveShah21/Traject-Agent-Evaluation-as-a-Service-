# Traject Benchmark Report

Generated automatically by `make benchmark` (`benchmarks/run_benchmark.py`).

## 1. Corpus & Experimental Setup

- **Dataset Cases:** 20 golden cases (`bench_case_01` through `bench_case_20`)
- **Total Traces Ingested:** 240 traces (1420 OTLP spans)
- **Null Runs:** 3 noise-perturbed runs (`severity=0.2, 0.3, 0.4`)
- **Perturbed Regression Runs:** 8 runs across 4 perturbation types (`prompt_change`, `model_swap`, `tool_schema_change`, `retrieval_corpus_change`) at mild (`0.35`) and severe (`0.85`) magnitudes

## 2. Headline Metrics

| Metric | Result |
| :--- | :--- |
| **Trajectory Reconstruction Accuracy** | **100.0%** (240/240 traces) |
| **Regression Detection Rate** | **87.5%** (7/8 perturbed runs) |
| **False-Positive Rate (Null Runs)** | **0.0%** (0/3 null runs) |
| **RCA Attribution Accuracy** | **14.3%** (1/7 detected regressions) |
| **Median Detection Latency** | **75.60 ms** |
| **Ingestion Throughput** | **953.7 traces/s** (5642.8 spans/s) |
| **Deterministic Rerun Check** | **IDENTICAL (PASS)** |

## 3. Detection Rate & RCA Attribution by Perturbation Type and Magnitude

| Run | Perturbation | Severity | Composite Score | Detected | Expected RCA | Observed RCA | Latency (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `baseline` | `none` | 0.00 | `1.0000` | NO | `UNKNOWN` | `UNKNOWN` | 619.99 |
| `null_noise_1` | `noise` | 0.20 | `1.0000` | NO | `UNKNOWN` | `UNKNOWN` | 86.77 |
| `null_noise_2` | `noise` | 0.30 | `1.0000` | NO | `UNKNOWN` | `UNKNOWN` | 54.92 |
| `null_noise_3` | `noise` | 0.40 | `1.0000` | NO | `UNKNOWN` | `UNKNOWN` | 49.87 |
| `prompt_mild` | `prompt_change` | 0.35 | `0.7600` | YES | `PROMPT_DRIFT` | `TOOL_INTERFACE_SHIFT` | 1726.07 |
| `prompt_severe` | `prompt_change` | 0.85 | `0.4300` | YES | `PROMPT_DRIFT` | `TOOL_INTERFACE_SHIFT` | 46.81 |
| `model_mild` | `model_swap` | 0.35 | `0.9100` | YES | `MODEL_DRIFT` | `TOOL_INTERFACE_SHIFT` | 42.72 |
| `model_severe` | `model_swap` | 0.85 | `0.7150` | YES | `MODEL_DRIFT` | `TOOL_INTERFACE_SHIFT` | 37.69 |
| `tool_mild` | `tool_schema_change` | 0.35 | `0.9400` | YES | `TOOL_INTERFACE_SHIFT` | `RETRIEVAL_DRIFT` | 76.32 |
| `tool_severe` | `tool_schema_change` | 0.85 | `0.8933` | YES | `TOOL_INTERFACE_SHIFT` | `RETRIEVAL_DRIFT` | 83.70 |
| `retr_mild` | `retrieval_corpus_change` | 0.35 | `0.9533` | NO | `RETRIEVAL_DRIFT` | `RETRIEVAL_DRIFT` | 74.88 |
| `retr_severe` | `retrieval_corpus_change` | 0.85 | `0.8867` | YES | `RETRIEVAL_DRIFT` | `RETRIEVAL_DRIFT` | 580.03 |

## 4. Dashboard Query Latency

| Endpoint | Latency (ms) |
| :--- | :--- |
| `GET /traces` | 9.97 |
| `GET /sessions` | 30.44 |
| `GET /evaluation-runs` | 16.87 |
| `GET /regressions` | 11.99 |
| `GET /score-history` | 2.68 |
| `POST /comparisons` | 8.78 |

## 5. Charts

### Composite Score Across Runs (with Baseline Mean & LCL)

![Benchmark Scores](charts/benchmark_scores.svg)

### Dashboard Query Latency

![Dashboard Query Latency](charts/benchmark_latency.svg)
