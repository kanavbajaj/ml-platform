# Load Test Results: ML Inference Service on Kubernetes

All numbers below were measured on a local kind cluster (laptop running Docker, the cluster and the load generator together), so absolute values are specific to this machine. Relative comparisons are the point.

## Setup (common to all runs)

- Service: FastAPI + uvicorn (1 worker per pod), scikit-learn logistic regression, image `ml-service:v2`
- Cluster: kind (`ml`), 2 replicas, rolling update with `maxUnavailable: 0`, `maxSurge: 1`
- Load generator: `hey` running as a pod inside the cluster (not via `kubectl port-forward`)
- Command: `hey -z 30s -c 50 -m POST -d '{"values":[5.1,3.5,1.4,0.2]}' http://ml-service/predict`
- Each configuration: 3 runs of 30 s, median reported
- Errors: none in any run (every response was HTTP 200)

## Baseline: CPU request 100m, limit 500m

| Run        | RPS     | p50 (ms) | p95 (ms) | p99 (ms) | Requests |
| ---------- | ------- | -------- | -------- | -------- | -------- |
| 1          | 680     | 78       | 146      | 192      | 20,423   |
| 2          | 887     | 70       | 99       | 171      | 26,723   |
| 3          | 805     | 64       | 98       | 167      | 24,170   |
| **Median** | **805** | **70**   | **99**   | **171**  |          |

Run-to-run spread in RPS: about +/-13%.

### CPU throttling during the baseline (one pod, one 30 s run)

Read from `/sys/fs/cgroup/cpu.stat` before and after the test:

| Counter        | Delta                                           |
| -------------- | ----------------------------------------------- |
| nr_periods     | 376                                             |
| nr_throttled   | 299 (about 80% of windows)                      |
| throttled_usec | 25.6 s total (about 86 ms per throttled window) |
| usage_usec     | 15.0 CPU-seconds                                |

Only one of the two pods was sampled; the other has the same limit and received a similar share of traffic, but was not measured.

## Experiment 1: CPU request 250m, limit 1000m

Only the CPU request and limit changed (YAML only, applied with `kubectl apply`).

| Run        | RPS       | p50 (ms) | p95 (ms) | p99 (ms) | Requests |
| ---------- | --------- | -------- | -------- | -------- | -------- |
| 1          | 1,900     | 24.3     | 40.0     | 65.7     | 57,032   |
| 2          | 1,940     | 23.9     | 39.5     | 64.2     | 58,237   |
| 3          | 1,940     | 23.9     | 39.3     | 64.3     | 58,226   |
| **Median** | **1,940** | **23.9** | **39.5** | **64.3** |          |

Run-to-run spread in RPS: about +/-1%.

### CPU throttling after the change (one pod)

| Reading                                               | nr_periods | nr_throttled | throttled_usec                            | usage_usec |
| ----------------------------------------------------- | ---------- | ------------ | ----------------------------------------- | ---------- |
| Around run 1 (window length not precisely controlled) | 516        | 279          | 1.0 s                                     | 30.2 CPU-s |
| Around runs 2 and 3                                   | 1,230      | 567 (46%)    | 2.6 s (about 4.5 ms per throttled window) | 60.5 CPU-s |

Throttled windows were still common, but each stall dropped from about 86 ms to a few milliseconds.

## Comparison

| Metric                   | 500m limit | 1000m limit | Change           |
| ------------------------ | ---------- | ----------- | ---------------- |
| Throughput (RPS, median) | 805        | 1,940       | 2.4x             |
| p50 latency              | 70 ms      | 23.9 ms     | -66%             |
| p95 latency              | 99 ms      | 39.5 ms     | -60%             |
| p99 latency              | 171 ms     | 64.3 ms     | -62%             |
| RPS spread across runs   | +/-13%     | +/-1%       | much more stable |

## Findings

1. Under the 500m limit, the service was bound by CFS CPU throttling, not by model inference time. Most scheduling windows were throttled and each stall was long.
2. Raising the CPU request/limit more than doubled throughput and cut p99 by about 62%, and it also made results much more repeatable.
3. At the 1000m limit each pod uses about one core and is still partly throttled. A single uvicorn process is limited to about one core by the GIL, so a further limit increase alone is unlikely to help.

## Caveats

- The request (100m to 250m) and the limit (500m to 1000m) were changed together, so the effect cannot be separated between the two.
- Load generator and cluster shared one laptop, so absolute numbers are not production figures.
- The 100m request / 500m limit baseline is intentionally modest; these results show the cost of a too-tight limit, not that the original numbers were a realistic production setting.

## Next experiments (not yet run)

- `async def predict` vs `def predict` (thread-pool overhead on a very cheap model)
- `--workers 2` with a 2000m limit, tracking memory per pod
- 2 pods x 1 worker vs 1 pod x 2 workers
- Rolling-deploy test under constant load (dropped requests)
- Pod time-to-ready
