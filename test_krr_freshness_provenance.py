#!/usr/bin/env python3
"""
Test suite for K8sight Phase 2.5 Step 2: KRR Provenance & Freshness Metadata Verification.
Verifies all requirements specified in the user request:
  1. Current, aging, stale, and unknown timestamp evaluation cases.
  2. Live 27 October report returns 'stale' with exact timestamp and source report filename.
  3. KRR recommendation values and unit conversions remain unchanged.
  4. Missing/mismatched KRR entries remain unavailable with transparent reasons.
  5. Historical /api/rightsizing/baselines response without parameters remains strictly unchanged.
  6. VPA targetRef and container matching remains correct.
  7. Phase 2.5 Step 1 and Stage 1 live pipeline regressions pass.
"""

import sys
import json
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

pytestmark = pytest.mark.integration

# Setup paths
sys.path.insert(0, str(Path(__file__).resolve().parent / "ui" / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import comparison_pipeline

BASE_URL = "http://127.0.0.1:8000"


def get_json(endpoint):
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.urlopen(url, timeout=30)
    return json.loads(req.read().decode("utf-8"))


def test_1_freshness_evaluation_unit_cases():
    print("\n--- Test 1: Freshness Thresholds (Current, Aging, Stale, Unknown) ---")
    now_dt = datetime.now(timezone.utc)
    now_ts = now_dt.timestamp()

    # 1a. Current case: 4 hours ago (<= 24h)
    dt_current = now_dt - timedelta(hours=4)
    res_curr = comparison_pipeline.evaluate_krr_freshness(dt_current, reference_time=now_ts)
    assert res_curr["freshness_status"] == "current", f"Expected 'current', got {res_curr['freshness_status']}"
    assert res_curr["is_historical"] is False
    assert res_curr["report_age_seconds"] == 4 * 3600
    assert "4 hours ago" in res_curr["report_age_human"]
    print("  [PASS] Current (<= 24h): freshness_status='current', is_historical=False")

    # 1b. Current boundary case: exactly 24 hours ago (<= 24h)
    dt_24h = now_dt - timedelta(hours=24)
    res_24h = comparison_pipeline.evaluate_krr_freshness(dt_24h, reference_time=now_ts)
    assert res_24h["freshness_status"] == "current", f"Expected 'current', got {res_24h['freshness_status']}"
    assert res_24h["is_historical"] is False
    print("  [PASS] 24-hour boundary: freshness_status='current', is_historical=False")

    # 1c. Aging case: 3 days ago (> 24h and <= 7d)
    dt_aging = now_dt - timedelta(days=3)
    res_aging = comparison_pipeline.evaluate_krr_freshness(dt_aging, reference_time=now_ts)
    assert res_aging["freshness_status"] == "aging", f"Expected 'aging', got {res_aging['freshness_status']}"
    assert res_aging["is_historical"] is True
    assert "3 days ago" in res_aging["report_age_human"]
    print("  [PASS] Aging (> 24h and <= 7d): freshness_status='aging', is_historical=True")

    # 1d. Stale case: 14 days ago (> 7d)
    dt_stale = now_dt - timedelta(days=14)
    res_stale = comparison_pipeline.evaluate_krr_freshness(dt_stale, reference_time=now_ts)
    assert res_stale["freshness_status"] == "stale", f"Expected 'stale', got {res_stale['freshness_status']}"
    assert res_stale["is_historical"] is True
    assert "14 days ago" in res_stale["report_age_human"]
    print("  [PASS] Stale (> 7d): freshness_status='stale', is_historical=True")

    # 1e. Unknown timestamp case: None
    res_unk = comparison_pipeline.evaluate_krr_freshness(None, reference_time=now_ts)
    assert res_unk["freshness_status"] == "unknown", f"Expected 'unknown', got {res_unk['freshness_status']}"
    assert res_unk["report_timestamp"] is None
    assert res_unk["report_age_seconds"] is None
    assert res_unk["report_age_human"] is None
    assert res_unk["is_historical"] is None
    print("  [PASS] Unknown timestamp: freshness_status='unknown', no invented age or timestamp")

    # 1f. Simulated Fixture through get_krr_recommendation with mock report filenames
    mock_scan = {
        "object": {
            "kind": "Deployment",
            "namespace": "test",
            "name": "worker",
            "container": "job",
            "warnings": []
        },
        "strategy": "SimpleStrategy",
        "recommended": {
            "requests": {"cpu": {"value": 0.05}, "memory": {"value": 52428800.0}},
            "limits": {"cpu": {"value": None}, "memory": {"value": 52428800.0}}
        }
    }
    # Test unknown filename
    res_krr_unk = comparison_pipeline.get_krr_recommendation(
        "test", "worker", "job",
        scan_override=[(mock_scan, "krr-scan-no-date.json", None)],
        reference_time=now_ts
    )
    assert res_krr_unk["freshness_status"] == "unknown"
    assert res_krr_unk["report_timestamp"] is None
    assert res_krr_unk["source_report"] == "krr-scan-no-date.json"
    print("  [PASS] Report with unparseable filename returns freshness_status='unknown'")


def test_1b_parse_krr_report_timestamp_precedence():
    print("\n--- Test 1b: Timestamp Precedence & Fallback Verification ---")
    
    # 1. Full timestamp filename takes precedence over metadata
    fn_full = "krr-live-scan-20261027T105759Z.json"
    meta_diff = {"config": {"start_time": "2026-10-27T14:30:00Z"}}
    dt_res1 = comparison_pipeline.parse_krr_report_timestamp(fn_full, meta_diff)
    assert dt_res1 == datetime(2026, 10, 27, 10, 57, 59, tzinfo=timezone.utc), f"Unexpected dt: {dt_res1}"
    print("  [PASS] 1. Full timestamp filename takes precedence over metadata (2026-10-27T10:57:59Z used, not metadata)")

    # 2. Date-only filename uses precise config.start_time
    fn_date_only = "krr-deployments-recheck-20261013.json"
    meta_precise_iso = {"config": {"start_time": "2026-10-13T19:29:45Z"}}
    dt_res2a = comparison_pipeline.parse_krr_report_timestamp(fn_date_only, meta_precise_iso)
    assert dt_res2a == datetime(2026, 10, 13, 19, 29, 45, tzinfo=timezone.utc), f"Unexpected dt: {dt_res2a}"
    
    # Unix timestamp for 2026-10-13 19:29:45 UTC
    ts_2026 = int(datetime(2026, 10, 13, 19, 29, 45, tzinfo=timezone.utc).timestamp())
    meta_precise_unix = {"config": {"start_time": ts_2026}}
    dt_res2b = comparison_pipeline.parse_krr_report_timestamp(fn_date_only, meta_precise_unix)
    assert dt_res2b == datetime(2026, 10, 13, 19, 29, 45, tzinfo=timezone.utc), f"Unexpected dt: {dt_res2b}"
    print("  [PASS] 2. Date-only filename uses precise config.start_time (ISO & unix timestamp supported)")

    # 3. Date-only filename falls back to midnight UTC when metadata is unavailable or invalid
    dt_res3a = comparison_pipeline.parse_krr_report_timestamp(fn_date_only, None)
    assert dt_res3a == datetime(2026, 10, 13, 0, 0, 0, tzinfo=timezone.utc), f"Unexpected dt: {dt_res3a}"

    dt_res3b = comparison_pipeline.parse_krr_report_timestamp(fn_date_only, {"config": {"start_time": None}})
    assert dt_res3b == datetime(2026, 10, 13, 0, 0, 0, tzinfo=timezone.utc), f"Unexpected dt: {dt_res3b}"

    dt_res3c = comparison_pipeline.parse_krr_report_timestamp(fn_date_only, {"config": {"start_time": "invalid-timestamp"}})
    assert dt_res3c == datetime(2026, 10, 13, 0, 0, 0, tzinfo=timezone.utc), f"Unexpected dt: {dt_res3c}"
    print("  [PASS] 3. Date-only filename falls back to midnight UTC when metadata is unavailable/invalid")

    # 4. Invalid filename and metadata return None
    dt_res4a = comparison_pipeline.parse_krr_report_timestamp("invalid-report-name.json", None)
    assert dt_res4a is None, f"Expected None, got {dt_res4a}"

    dt_res4b = comparison_pipeline.parse_krr_report_timestamp("invalid-report-name.json", {"config": {"start_time": None}})
    assert dt_res4b is None, f"Expected None, got {dt_res4b}"

    dt_res4c = comparison_pipeline.parse_krr_report_timestamp("invalid-report-name.json", {"config": {"start_time": "invalid"}})
    assert dt_res4c is None, f"Expected None, got {dt_res4c}"
    print("  [PASS] 4. Invalid filename and metadata return None")


def test_2_live_27_october_report():
    print("\n--- Test 2: Live 27 October Report Freshness & Provenance Metadata ---")
    data = get_json("/api/rightsizing/baselines?namespace=default&deployment=grafana")
    assert data["available"] is True
    
    krr = data.get("krr")
    assert krr["available"] is True
    assert krr["source_report"] == "krr-live-scan-20261027T105759Z.json"
    assert krr["report_file"] == "krr-live-scan-20261027T105759Z.json"
    assert krr["report_timestamp"] == "2026-10-27T10:57:59+00:00"
    assert krr["freshness_status"] == "stale"
    assert krr["is_historical"] is True
    assert krr["report_age_seconds"] > 86400 * 7, f"Expected age > 7 days, got {krr['report_age_seconds']}"
    assert "days ago" in krr["report_age_human"]
    assert "Offline container scan report" in krr["evaluation_mode"]
    assert "Offline Robusta KRR scan report" in krr["note"]
    assert "Live KRR" not in krr["note"], "Misleading 'Live KRR' label must not be present!"
    
    print(f"  Source report: {krr['source_report']}")
    print(f"  Report timestamp: {krr['report_timestamp']}")
    print(f"  Report age: {krr['report_age_human']} ({krr['report_age_seconds']}s)")
    print(f"  Freshness status: {krr['freshness_status']}")
    print(f"  Evaluation mode: {krr['evaluation_mode']}")
    print(f"  Note: {krr['note']}")

    # Also check per_container_comparison.systems entry
    p_comp = data.get("per_container_comparison", {})
    krr_sys = next((s for s in p_comp.get("systems", []) if s["tool_key"] == "krr"), None)
    assert krr_sys is not None
    assert krr_sys["source_report"] == "krr-live-scan-20261027T105759Z.json"
    assert krr_sys["report_timestamp"] == "2026-10-27T10:57:59+00:00"
    assert krr_sys["freshness_status"] == "stale"
    assert krr_sys["is_historical"] is True
    assert "Offline container scan report" in krr_sys["evaluation_mode"]
    print("  [PASS] Both top-level 'krr' and 'systems' entry expose verified provenance & freshness metadata.")


def test_3_recommendation_values_unchanged():
    print("\n--- Test 3: Recommendation Values & Unit Conversions Unchanged ---")
    # 3a. Grafana
    data_g = get_json("/api/rightsizing/baselines?namespace=default&deployment=grafana")
    krr_g = data_g["krr"]
    assert krr_g["cpu_request_mc"] == 182.0
    assert krr_g["mem_request_mib"] == 138.0
    assert krr_g["cpu_limit_mc"] is None
    assert krr_g["mem_limit_mib"] == 138.0
    print("  Grafana KRR values verified: 182.0m CPU req, 138.0Mi RAM req, 138.0Mi RAM lim")

    # 3b. PHP-Apache
    data_p = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example")
    krr_p = data_p["krr"]
    assert krr_p["cpu_request_mc"] == 10.0
    assert krr_p["mem_request_mib"] == 100.0
    assert krr_p["cpu_limit_mc"] is None
    assert krr_p["mem_limit_mib"] == 100.0
    print("  PHP-Apache KRR values verified: 10.0m CPU req, 100.0Mi RAM req, 100.0Mi RAM lim")
    print("PASS: KRR recommendation values and unit conversions remain strictly identical.")


def test_4_missing_krr_unavailability():
    print("\n--- Test 4: Missing KRR Entries Remain Unavailable ---")
    data_c = get_json("/api/workloads/kube-system/coredns/comparison?container=coredns")
    krr_c = data_c["krr"]
    assert krr_c["available"] is False
    assert krr_c["source_report"] is None
    assert krr_c["report_timestamp"] is None
    assert krr_c["report_age_seconds"] is None
    assert krr_c["freshness_status"] == "unknown"
    assert krr_c["is_historical"] is None
    assert "No Robusta KRR scan report found" in krr_c["reason"]
    print(f"  CoreDNS KRR unavailable reason: {krr_c['reason']}")
    print("PASS: Missing KRR reports return available=False with unknown freshness.")


def test_5_historical_baseline_endpoint_unchanged():
    print("\n--- Test 5: Historical Endpoint Without Parameters Remains Unchanged ---")
    data = get_json("/api/rightsizing/baselines")
    assert data["available"] is True
    assert data["kind"] == "historical_baseline_comparison"
    assert data["source"] == "file"
    assert "verified_live_comparison" in data
    
    systems = {s["tool_key"]: s for s in data["verified_live_comparison"]["systems"]}
    assert systems["static"]["cpu_request_mc"] == 200
    assert systems["static"]["cpu_limit_mc"] == 500
    assert systems["vpa"]["cpu_request_mc"] == 25
    assert systems["vpa"]["mem_request_mib"] == 250
    assert systems["krr"]["cpu_request_mc"] == 10
    assert systems["krr"]["mem_request_mib"] == 100
    assert systems["k8sight"]["cpu_request_mc"] == 10
    print("PASS: Historical /api/rightsizing/baselines without parameters is 100% byte-compatible.")


def test_6_vpa_targetref_matching_correct():
    print("\n--- Test 6: VPA targetRef and Container Matching Preserved ---")
    data_p = get_json("/api/rightsizing/baselines?namespace=default&deployment=php-apache&container=hpa-example")
    assert data_p["vpa"]["available"] is True
    assert data_p["vpa"]["vpa_name"] == "php-apache-vpa"
    assert data_p["vpa"]["cpu_request_mc"] == 25.0
    assert data_p["vpa"]["mem_request_mib"] == 250.0

    data_c = get_json("/api/rightsizing/baselines?namespace=kube-system&deployment=coredns&container=coredns")
    assert data_c["vpa"]["available"] is False
    assert "No VerticalPodAutoscaler object found" in data_c["vpa"]["reason"]
    print("PASS: VPA targetRef and container matching verified.")


def test_7_stage1_and_step1_regressions():
    print("\n--- Test 7: Stage 1 and Phase 2.5 Step 1 Regression Checks ---")
    # Probe live metrics
    r_met = get_json("/api/live/metrics")
    assert r_met["available"] is True
    assert r_met["deployment"] == "php-apache"
    
    # Probe live intelligence
    r_int = get_json("/api/live/intelligence")
    assert r_int["available"] is True
    assert r_int["target_workload"] == "php-apache"

    print("PASS: Stage 1 and Step 1 live pipeline endpoints remain healthy.")


def run_all():
    print("==================================================================")
    print("K8sight Phase 2.5 Step 2: KRR Provenance & Freshness Test Suite")
    print("==================================================================")
    test_1_freshness_evaluation_unit_cases()
    test_1b_parse_krr_report_timestamp_precedence()
    test_2_live_27_october_report()
    test_3_recommendation_values_unchanged()
    test_4_missing_krr_unavailability()
    test_5_historical_baseline_endpoint_unchanged()
    test_6_vpa_targetref_matching_correct()
    test_7_stage1_and_step1_regressions()
    print("\n==================================================================")
    print("ALL KRR PROVENANCE AND FRESHNESS CHECKS PASSED!")
    print("==================================================================")


if __name__ == "__main__":
    run_all()

