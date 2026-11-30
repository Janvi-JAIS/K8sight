# K8sight Day 4 — Baseline Recommendation Comparison

This report compares right-sizing recommendations for `php-apache` (`hpa-example`) across:
1. **Static Baseline**: Current deployed configuration (200m/500m CPU, 64Mi/128Mi Memory)
2. **K8sight**: Pattern-specific right-sizing (classifier + CPU forecast + percentiles)
3. **Robusta KRR**: Prometheus-based cost and waste optimization report
4. **Kubernetes VPA**: In-cluster Vertical Pod Autoscaler Target recommendation

## 1. Unified Recommendation Matrix (Normalized)

All values normalized to **CPU millicores (m)** and **Memory MiB**.

| Tool | Workload Pattern | CPU Req (m) | CPU Lim (m) | Mem Req (Mi) | Mem Lim (Mi) | Δ CPU Req | Δ CPU Lim | Δ Mem Req | Δ Mem Lim |
|:---|:---|---:|---:|---:|---:|---:|---:|---:|---:|
| Static Baseline | deployed_config | 200 | 500 | 64 | 128 | +0.0% | +0.0% | +0.0% | +0.0% |
| K8sight | stable | 580 | 760 | 35 | 35 | +190.0% | +52.0% | -45.3% | -72.7% |
| K8sight | increasing | 580 | 760 | 110 | 135 | +190.0% | +52.0% | +71.9% | +5.5% |
| K8sight | periodic | 580 | 760 | 90 | 105 | +190.0% | +52.0% | +40.6% | -18.0% |
| K8sight | spike | 580 | 760 | 100 | 130 | +190.0% | +52.0% | +56.2% | +1.6% |
| K8sight | random_spike | 580 | 760 | 70 | 80 | +190.0% | +52.0% | +9.4% | -37.5% |
| Robusta KRR | aggregate | 10 | nan | 100 | 100 | -95.0% | +nan% | +56.2% | -21.9% |
| Kubernetes VPA | aggregate | 25 | nan | 250 | nan | -87.5% | +nan% | +290.6% | +nan% |

## 2. Field Coverage and Missing Data Indicators

| Tool | CPU Request | CPU Limit | Memory Request | Memory Limit | Sizing Scope |
|:---|:---:|:---:|:---:|:---:|:---|
| **Static Baseline** | Yes (200m) | Yes (500m) | Yes (64Mi) | Yes (128Mi) | Static cluster deployment |
| **K8sight** | Yes (580m) | Yes (760m) | Yes (35-110Mi) | Yes (35-135Mi) | Per-pattern active load phase |
| **Robusta KRR** | Yes (10m) | **Omitted** (null) | Yes (100Mi) | Yes (100Mi) | Long-term cluster history |
| **Kubernetes VPA** | Yes (25m) | **Omitted** (null) | Yes (250Mi) | **Omitted** (null) | In-cluster historical decay |

## 3. Safety-Relevant Observations

1. **CPU Limit Philosophy**:
   - **KRR** deliberately omits CPU limits (`null`) to eliminate CFS throttling risks, adhering to Kubernetes cost-optimization guidelines.
   - **VPA** recommender only generates target requests; limits must be derived by external update policies.
   - **K8sight** explicitly recommends CPU limits with 30% headroom over P99 and forecast peak, preventing runaway pods while containing blast radius.

2. **Risk of Aggressive CPU Reductions**:
   - KRR's recommendation of **10m CPU** (-95% from 200m) and VPA's **25m CPU** (-87.5%) reflect average idle/quiescent usage over long observation windows.
   - In active workload phases where load exceeds 400m CPU, setting a 10m or 25m request without dynamic autoscaling causes severe CPU starvation or queue buildup.
   - K8sight detects high-load workload patterns and recommends **580m CPU request**, maintaining performance headroom during active load.

3. **Memory Sizing Discrepancies**:
   - VPA recommends **250Mi Memory** (+290.6% increase), while KRR recommends **100Mi Memory** (+56.25%).
   - K8sight adapts memory recommendations per pattern (e.g. 35Mi for stable vs 110Mi for increasing), reflecting distinct memory retention profiles.

4. **Methodological Caveat**:
   > [!IMPORTANT]
   > Differences in recommendation values alone **do not prove which tool is more accurate**.
   > Each tool solves for different objective functions:
   > - KRR solves for cluster waste reclamation across long time windows.
   > - VPA solves for historical 95th-percentile container requests.
   > - K8sight solves for pattern-aware, forecast-driven dynamic headroom.

## 4. Evidence Sources Used
- Static Baseline: `/home/janvee/k8sight-locust/right_sizing_output/static_baseline.json`
- K8sight Recommendations: `/home/janvee/k8sight-locust/right_sizing_output/recommendations.json`
- Robusta KRR: `/home/janvee/k8sight-locust/reports/krr/krr-php-apache-summary.json`
- Kubernetes VPA: `/home/janvee/k8sight-locust/reports/vpa/php-apache-vpa.json`
