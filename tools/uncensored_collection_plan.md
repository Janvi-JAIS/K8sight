# K8sight — Uncensored CPU Telemetry Collection Plan

## 1. Executive Summary and Motivation

Under Linux Completely Fair Scheduler (CFS) bandwidth enforcement, container CPU usage is clipped whenever the quota allocated for the CFS period (typically 100ms) is exhausted:
$$\text{quota} = \text{limit} \times \text{cfs\_period\_us}$$

In the K8sight V2 dataset (`dataset_schema_v1/training_datasets/k8sight_cpu_memory_v2`), the reference workload `php-apache` was deployed with a static CPU limit of **500m** ($0.5$ cores). During active stress phases across 55 validated benchmark runs, direct CFS telemetry shows:
- **Mean CFS throttled-period ratio**: $83.24\%$
- **Median CFS throttled-period ratio**: $84.06\%$
- **Minimum throttled-period ratio**: $54.95\%$
- **Maximum throttled-period ratio**: $96.54\%$
- **Censored runs**: $55 / 55$ ($100.0\%$)

Because cAdvisor records *consumed* CPU cycles, CPU usage cannot physically exceed the 500m limit regardless of how many incoming HTTP requests are queued. Therefore, observed CPU usage under 500m represents a **right-censored distribution**, and recommendations derived from these observations represent a **mathematical lower bound**, not the true unconstrained workload demand.

To observe true peak demand, unconstrained burst dynamics, and eliminate CFS throttling, an **uncensored benchmark collection campaign** is required.

---

## 2. Target Workload Configuration

### A. Current Static Baseline (Censored)
```yaml
resources:
  requests:
    cpu: 200m
    memory: 64Mi
  limits:
    cpu: 500m      # <-- Source of CFS throttling
    memory: 128Mi
```

### B. Proposed Uncensored Configurations

#### Option 1: High-Ceiling Headroom (Recommended)
Raise the CPU limit to $2000\text{m}$ ($2.0$ cores), providing a $4\times$ headroom over the previous limit while retaining a safety boundary against runaway node-level starvation:
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: php-apache
  namespace: default
spec:
  template:
    spec:
      containers:
      - name: hpa-example
        image: registry.k8s.io/hpa-example
        resources:
          requests:
            cpu: 200m
            memory: 64Mi
          limits:
            cpu: 2000m     # 4x headroom to eliminate CFS quota clipping
            memory: 256Mi   # Scaled memory ceiling to prevent OOM under high concurrency
```

#### Option 2: Completely Unset Limit (Strictly Uncapped)
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: php-apache
  namespace: default
spec:
  template:
    spec:
      containers:
      - name: hpa-example
        image: registry.k8s.io/hpa-example
        resources:
          requests:
            cpu: 200m
            memory: 64Mi
          # limits: omitted (cgroups cpu.max = max)
```
*Note: Option 2 requires a dedicated node or strict node-level monitoring to ensure Kubernetes system daemons (`kubelet`, `containerd`) are not starved.*

---

## 3. Infrastructure & Cluster Requirements

1. **Host CPU Capacity**:
   - Host node must provide at least **4 allocatable physical/virtual cores** (e.g. Minikube `--cpus=4 --memory=8192`).
   - If executed on a single-node cluster, Locust generator must be pinned or rate-limited to avoid competing for CPU cycles with the target workload.
2. **Prometheus / cAdvisor Verification**:
   - Verify `container_cpu_cfs_throttled_periods_total` and `container_cpu_cfs_periods_total` are actively scraped at $\le 15\text{s}$ intervals.
   - Verify `kube_pod_container_status_last_terminated_reason` and restart counts are monitored to catch any unexpected evictions or OOM events.

---

## 4. Benchmark Execution Campaign

The campaign follows the existing 5 workload patterns across 3 replicates per pattern (15 benchmark runs):

| Pattern | Load Behavior | Target Concurrency | Replicates | Total Duration |
|:---|:---|:---:|:---:|:---:|
| `stable` | Constant plateau | 10 users | 3 | 1200s (20m) |
| `increasing` | Stepwise ramp | 2 $\to$ 20 users | 3 | 1200s (20m) |
| `periodic` | Sinusoidal oscillation | 4 $\leftrightarrow$ 16 users | 3 | 1200s (20m) |
| `spike` | Deterministic burst pulse | 20 users peak | 3 | 1200s (20m) |
| `random_spike` | Stochastic burst pulses | 4–24 users | 3 | 1200s (20m) |

### Run Timing Schedule:
- **Baseline Phase**: First 120s (quiescent idle check).
- **Active Stress Phase**: 120s – 1020s (900s load generation).
- **Cooldown Phase**: 1020s – 1200s (180s return to idle).

---

## 5. Automated Telemetry Validation & Acceptance Criteria

Each collected run record must pass strict uncensored criteria in `experiment_kit/collector/schema_integration.py`:

1. **CFS Throttled Ratio Check**:
   $$\text{cfs\_throttled\_period\_ratio} = \frac{\Delta \text{cfs\_throttled\_periods}}{\Delta \text{cfs\_periods}} \le 0.01 \quad (1.0\%)$$
   *Any run with throttling $> 1.0\%$ must be rejected as partially censored.*
2. **Near-Limit Proximity Check**:
   $$\text{frac\_samples\_near\_limit\_10pct} \le 0.05 \quad (5.0\%)$$
   *Observations must not cluster within 10% of the 2000m ceiling.*
3. **Censoring Flag**:
   $$\text{is\_potentially\_censored} == \text{False}$$
   $$\text{cpu\_estimate\_type} == \text{"UNCONSTRAINED"}$$
4. **Complete Observation Ingestion**:
   - Zero missing timestamps in the active window.
   - Zero pod restarts during active benchmark execution (`restart_count == 0`).

---

## 6. Execution Command Sequence

```bash
# 1. Update deployment resources in cluster
kubectl set resources deployment php-apache \
  --requests=cpu=200m,memory=64Mi \
  --limits=cpu=2000m,memory=256Mi \
  -n default

# 2. Wait for rollout
kubectl rollout status deployment/php-apache -n default

# 3. Launch uncensored experiment using configuration template
python3 experiment_kit/launcher.py \
  --config experiment_kit/uncensored_experiment_config.json \
  --run-id uncensored-php-apache-stable-001 \
  --pattern stable \
  --load-level high \
  --duration 1200

# 4. Ingest and recompute right-sizing with unconstrained distributions
python3 right_sizing_engine.py \
  --project-dir . \
  --dataset dataset_schema_v1/training_datasets/k8sight_cpu_memory_uncensored/split_mapping.json \
  --output-dir right_sizing_output_uncensored
```
