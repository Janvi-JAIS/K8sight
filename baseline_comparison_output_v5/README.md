# K8sight — Multi-Baseline Recommendation Comparison (v5: V2 Dataset Evaluation)

This report evaluates resource sizing recommendations for `php-apache` (`hpa-example`) across:
1. **Static Baseline**: Reference configuration deployed during benchmark runs (200m/500m CPU, 64Mi/128Mi Memory)
2. **K8sight**: Pattern-aware, forecast-driven dynamic right-sizing (+15% req, +30% lim over higher of P90/P99 and forecast)
3. **Robusta KRR (Configured Strategy)**: Offline evaluation applying KRR v1.29.0 simple strategy math and `--memory_min_value=100Mi` floor
4. **Robusta KRR (Empirical Estimate)**: Unclamped empirical sizing ($P_{95}$ CPU request, peak memory + 15% buffer)
5. **Robusta KRR (Historical Scan)**: Cold-start fallback from early cluster scan (Oct 13, 2026)
6. **Kubernetes VPA (Historical Snapshot)**: In-cluster idle-decay floor across 14 days of quiescent history (Oct 12–27, 2026)

## 1. Unified Recommendation Matrix (Normalized)

All values normalized to **CPU millicores (m)** and **Memory MiB**.

| Tool | Workload Pattern | Evaluation Mode | Honest Provenance Label | CPU Req (m) | CPU Lim (m) | Mem Req (Mi) | Mem Lim (Mi) | Unclamped Mem (Mi) | Δ CPU Req | Δ Mem Req |
|:---|:---|:---|:---|---:|---:|---:|---:|---:|---:|---:|
| Static Baseline | deployed_config | deployed_configuration | Reference deployed configuration | 200 | 500 | 64 | 128 | 64 | +0.0% | +0.0% |
| K8sight | stable | forecast_informed_active | Pattern-specific forecast-informed dynamic headroom | 680 | 890 | 25 | 40 | 25 | +240.0% | -60.9% |
| K8sight | increasing | forecast_informed_active | Pattern-specific forecast-informed dynamic headroom | 680 | 890 | 25 | 40 | 25 | +240.0% | -60.9% |
| K8sight | periodic | forecast_informed_active | Pattern-specific forecast-informed dynamic headroom | 580 | 760 | 35 | 45 | 35 | +190.0% | -45.3% |
| K8sight | spike | forecast_informed_active | Pattern-specific forecast-informed dynamic headroom | 570 | 750 | 45 | 60 | 45 | +185.0% | -29.7% |
| K8sight | random_spike | forecast_informed_active | Pattern-specific forecast-informed dynamic headroom | 570 | 750 | 40 | 50 | 40 | +185.0% | -37.5% |
| Robusta KRR (Configured Strategy) | increasing | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 501 | NOT_PROVIDED | 100 | 100 | 23 | +150.5% | +56.2% |
| Robusta KRR (Configured Strategy) | increasing | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 495 | NOT_PROVIDED | 100 | 100 | 23 | +147.5% | +56.2% |
| Robusta KRR (Configured Strategy) | periodic | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 500 | NOT_PROVIDED | 100 | 100 | 39 | +150.0% | +56.2% |
| Robusta KRR (Configured Strategy) | periodic | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 501 | NOT_PROVIDED | 100 | 100 | 34 | +150.5% | +56.2% |
| Robusta KRR (Configured Strategy) | random_spike | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 494 | NOT_PROVIDED | 100 | 100 | 33 | +147.0% | +56.2% |
| Robusta KRR (Configured Strategy) | random_spike | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 493 | NOT_PROVIDED | 100 | 100 | 37 | +146.5% | +56.2% |
| Robusta KRR (Configured Strategy) | spike | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 500 | NOT_PROVIDED | 100 | 100 | 47 | +150.0% | +56.2% |
| Robusta KRR (Configured Strategy) | spike | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 499 | NOT_PROVIDED | 100 | 100 | 43 | +149.5% | +56.2% |
| Robusta KRR (Configured Strategy) | stable | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 431 | NOT_PROVIDED | 100 | 100 | 23 | +115.5% | +56.2% |
| Robusta KRR (Configured Strategy) | stable | krr_configured_strategy_offline_estimate | KRR-inspired offline estimate (configured floor 100Mi) | 495 | NOT_PROVIDED | 100 | 100 | 22 | +147.5% | +56.2% |
| Robusta KRR (Empirical Estimate) | increasing | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 501 | NOT_PROVIDED | 23 | 23 | 23 | +150.5% | -64.1% |
| Robusta KRR (Empirical Estimate) | increasing | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 495 | NOT_PROVIDED | 23 | 23 | 23 | +147.5% | -64.1% |
| Robusta KRR (Empirical Estimate) | periodic | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 500 | NOT_PROVIDED | 39 | 39 | 39 | +150.0% | -39.1% |
| Robusta KRR (Empirical Estimate) | periodic | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 501 | NOT_PROVIDED | 34 | 34 | 34 | +150.5% | -46.9% |
| Robusta KRR (Empirical Estimate) | random_spike | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 494 | NOT_PROVIDED | 33 | 33 | 33 | +147.0% | -48.4% |
| Robusta KRR (Empirical Estimate) | random_spike | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 493 | NOT_PROVIDED | 37 | 37 | 37 | +146.5% | -42.2% |
| Robusta KRR (Empirical Estimate) | spike | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 500 | NOT_PROVIDED | 47 | 47 | 47 | +150.0% | -26.6% |
| Robusta KRR (Empirical Estimate) | spike | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 499 | NOT_PROVIDED | 43 | 43 | 43 | +149.5% | -32.8% |
| Robusta KRR (Empirical Estimate) | stable | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 431 | NOT_PROVIDED | 23 | 23 | 23 | +115.5% | -64.1% |
| Robusta KRR (Empirical Estimate) | stable | krr_inspired_empirical_estimate | KRR-inspired offline estimate (empirical peak + 15%) | 495 | NOT_PROVIDED | 22 | 22 | 22 | +147.5% | -65.6% |
| Robusta KRR | aggregate | historical_cold_start_fallback | KRR-inspired offline estimate (historical scan fallback) | 10 | NOT_PROVIDED | 100 | 100 | 100 | -95.0% | +56.2% |
| Kubernetes VPA | aggregate | historical_idle_decay_floor | Historical idle snapshot, not concurrent | 25 | NOT_PROVIDED | 250 | NOT_PROVIDED | 250 | -87.5% | +290.6% |

## 2. Evaluation Mode Definitions & Fidelity Scope

| Evaluation Mode | Scope & Context | Input Window | Limits Handled | Memory Floor Applied | Sizing Purpose |
|:---|:---|:---|:---:|:---:|:---|
| **deployed_configuration** | Reference deployment manifest | Benchmark runs | Yes (500m / 128Mi) | N/A | Static cluster allocation |
| **forecast_informed_active** | Pattern-specific dynamic headroom | 5m active stress | Yes (730m-930m CPU) | Policy floor (40Mi) | Burst containment & headroom |
| **krr_configured_strategy_offline_estimate** | KRR v1.29.0 runner math + floor | 5m active stress | Unset CPU, Equal Mem | Yes (100Mi) | Sizing output under default KRR CLI |
| **krr_inspired_empirical_estimate** | KRR v1.29.0 mathematical core | 5m active stress | Unset CPU, Equal Mem | No (unclamped 22-47Mi) | Empirical resource requirement |
| **historical_cold_start_fallback** | Early cluster scan fallback | Oct 13 missing history | Unset CPU, Equal Mem | Yes (100Mi) | Cold-start floor due to missing data |
| **historical_idle_decay_floor** | In-cluster historical decay | 14-day idle checkpoint | Unset (null) | Recommender min (25m) | Quiescent lifetime baseline |

## 3. Verified KRR v1.29.0 Code Semantics & Identified Discrepancies

Based on direct inspection of the container image `us-central1-docker.pkg.dev/genuine-flight-317411/devel/krr:v1.29.0`:
1. **Memory Minimum Value Floor Enforcement**:
   - Source: `/app/robusta_krr/core/runner.py:285-320` (`__get_resource_minimal`, `_round_value`, `_format_result`).
   - Behavior: The runner enforces `max(rounded, 1024**2 * settings.memory_min_value)`. Because `--memory_min_value` defaults to `100`, any recommendation below 100 MiB is clamped to 100 MiB.
   - Distinction: Both the clamped configured output (100 MiB) and the empirical unclamped proposal (22–47 MiB) are transparently reported.
2. **Memory Limit Semantics**:
   - Source: `/app/robusta_krr/strategies/simple.py:155` (`ResourceRecommendation(request=memory_usage, limit=memory_usage)`).
   - Behavior: Memory limit strictly equals memory request under the simple strategy.
3. **Metric Semantics & Sampling Differences**:
   - Source: `/app/robusta_krr/core/integrations/prometheus/metrics/cpu.py:30-45` (`PercentileCPULoader`).
   - Difference 1: Live KRR issues `quantile_over_time(0.95, max(rate(...[{step}]))[duration:{step}])` evaluated by Prometheus TSDB.
   - Difference 2: Archived traces pre-aggregated CPU rate with a 60s lookback (`rate(...[60s])`) on a 15s scraping interval.
   - Difference 3: Live KRR requires `history_duration >= 3h` and `points_required >= 100`. The 5-minute active window contains 20–21 points.
   - Conclusion: Due to these differences, offline active evaluation is properly designated as a **KRR-inspired empirical estimate**.

## 4. Verified Repository Presence: KRR and VPA Report Artifacts

Physical inspection of the repository verified the presence and authenticity of the historical baseline reports:
- **Robusta KRR Summary Report**: `/home/janvee/k8sight-locust/reports/krr/krr-php-apache-summary.json`
  - Status: Present on disk (size: 1,750 bytes), verified JSON schema, tracked in git.
  - Sizing Context: Scan conducted 2026-10-13 prior to load tests; Prometheus pod discovery failed (`NoPrometheusPods`).
  - Recommendation: Reported 10m CPU and 100Mi memory values are configured runner minimum fallbacks, not active workload recommendations.
- **Kubernetes VPA CRD Export**: `/home/janvee/k8sight-locust/reports/vpa/php-apache-vpa.json`
  - Status: Present on disk (size: 2,418 bytes), verified JSON schema, tracked in git.
  - Sizing Context: 14-day quiescent cluster state across 5,171 samples (99.9% idle); VPA Target recommends 25m CPU and 250Mi memory.
  - Recommendation: Accurately reflects exponential decay floor under idle conditions; limits unset by design.

## 5. Trace-Only Outcome Replay Metrics & Disclaimers

> [!IMPORTANT]
> **Trace-Only Outcome Replay Disclaimer**:
> The metrics below are simulated post-hoc replays of historical benchmark observation traces against candidate resource limits.
> They do NOT represent live cluster measurements under dynamic closed-loop control or mutating autoscaling.

| Candidate Configuration | CPU Limit Policy | Memory Limit Policy | Mean Trace Replay Throttling Risk | Mean Trace Replay OOM Risk |
|:---|:---|:---|---:|---:|
| **Static Baseline** | Fixed 500m limit | Fixed 128Mi limit | 3.0% | 0.0% |
| **K8sight** | Dynamic 730m–930m limit | Dynamic 40Mi–60Mi limit | 0.0% | 0.0% |
| **Robusta KRR (Configured)** | Unset (null) | 100Mi floor limit | 0.0% (unconstrained) | 0.0% |
| **Robusta KRR (Empirical)** | Unset (null) | Peak + 15% limit | 0.0% (unconstrained) | 0.0% |
| **Kubernetes VPA** | Unset (null) | Unset (null) | 0.0% (unconstrained) | 0.0% (unconstrained) |

## 6. Methodological Disclaimers
> [!IMPORTANT]
> This report is strictly an **advisory resource-sizing comparison**.
> All benchmark runs in `dataset_schema_v1` were executed exclusively under the Static Baseline.
> Neither VPA, KRR, nor K8sight recommendations were applied to live pods during benchmarks.
> No claim is made that any approach achieved superior runtime latency, higher throughput, or lower measured throttling under applied closed-loop autoscaling.

## 7. Evidence Sources Used
- Static Baseline: `right_sizing_output_v3/static_baseline.json`
- K8sight Recommendations: `right_sizing_output_v3/recommendations.json`
- Robusta KRR Offline Evaluation: 10 held-out test runs from `split_mapping.json`
- Robusta KRR Historical Scan: `/home/janvee/k8sight-locust/reports/krr/krr-php-apache-summary.json`
- Kubernetes VPA Historical Snapshot: `/home/janvee/k8sight-locust/reports/vpa/php-apache-vpa.json`
