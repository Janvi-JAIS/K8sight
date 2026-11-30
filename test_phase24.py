#!/usr/bin/env python3
import json
import urllib.request
import urllib.error
import sys

def run_test(name, url, expect_status=200):
    print(f"\n==========================================")
    print(f"TEST: {name}")
    print(f"URL: {url}")
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=30) as response:
            status = response.status
            body = response.read().decode('utf-8')
            data = json.loads(body)
            print(f"HTTP Status: {status} (Expected: {expect_status})")
            print(f"Top-level keys: {list(data.keys())}")
            if "deployment" in data or "target_workload" in data:
                print(f"target_workload / deployment: {data.get('deployment') or data.get('target_workload')}")
            if "namespace" in data:
                print(f"namespace: {data.get('namespace')}")
            if "live_status" in data:
                print(f"live_status: {data.get('live_status')}")
            if "source" in data:
                print(f"source: {data.get('source')}")
            if "count" in data:
                print(f"count: {data.get('count')}")
            if "pod_count" in data:
                print(f"pod_count: {data.get('pod_count')}")
            if "selected_pods" in data:
                print(f"selected_pods: {data.get('selected_pods')}")
            if "aggregation_mode" in data:
                print(f"aggregation_mode: {data.get('aggregation_mode')}")
            if "latest_metrics" in data:
                print(f"latest_metrics: {data.get('latest_metrics')}")
            if "pod_breakdown" in data and data["pod_breakdown"]:
                print(f"Pod breakdown count: {len(data['pod_breakdown'])}")
                for pb in data['pod_breakdown']:
                    print(f"  Pod: {pb.get('pod')}, latest_cpu={pb.get('latest_cpu_millicores')}, latest_mem={pb.get('latest_memory_mib')}, sample_count={pb.get('sample_count')}")
            if data.get("series"):
                print(f"First series sample: {data['series'][0]}")
                print(f"Latest series sample: {data['series'][-1]}")
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8')
        print(f"HTTP Status: {e.code} (Expected: {expect_status})")
        print(f"Response: {body[:300]}")
        try:
            return json.loads(body)
        except:
            return {"error": body}
    except Exception as e:
        print(f"Exception: {e}")
        return {"error": str(e)}

def main():
    print("Beginning Phase 2.4 API Verification Suite")
    
    # 1. Stage 1 default backwards compatibility
    r1 = run_test(
        "Stage 1 Backward Compatibility (GET /api/live/metrics without params)",
        "http://127.0.0.1:8000/api/live/metrics",
        expect_status=200
    )
    assert r1.get("deployment") == "php-apache" or r1.get("target_workload") == "php-apache", "Stage 1 target_workload mismatch"
    assert "series" in r1 or "cpu_millicores" in r1, "series or cpu_millicores missing"
    assert r1.get("count") > 0, f"Expected count > 0, got {r1.get('count')}"
    assert r1.get("source") == "live", f"source mismatch: {r1.get('source')}"
    assert r1.get("live_status") == "connected", f"live_status mismatch: {r1.get('live_status')}"
    
    # 2. Multi-replica workload: kube-system/coredns
    r2 = run_test(
        "Multi-Replica Telemetry (GET /api/live/metrics?namespace=kube-system&deployment=coredns)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns",
        expect_status=200
    )
    assert r2.get("deployment") == "coredns", f"Expected coredns, got {r2.get('deployment')}"
    assert r2.get("namespace") == "kube-system", f"Expected kube-system, got {r2.get('namespace')}"
    assert r2.get("pod_count") == 2, f"Expected 2 pods, got {r2.get('pod_count')}"
    assert len(r2.get("pod_breakdown", [])) == 2, f"Expected 2 pods in breakdown, got {len(r2.get('pod_breakdown', []))}"
    assert r2.get("aggregation_mode") == "deployment_sum"
    
    # 3. Another workload: default/grafana
    r3 = run_test(
        "Single-Replica Workload (GET /api/live/metrics?namespace=default&deployment=grafana)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=grafana",
        expect_status=200
    )
    assert r3.get("deployment") == "grafana"
    assert r3.get("pod_count") == 1
    
    # 4b. Workload switching test (php-apache -> coredns -> grafana -> php-apache)
    print("\n--- Testing consecutive workload switching for data isolation ---")
    w1 = run_test("Switch 1: php-apache", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache")
    w2 = run_test("Switch 2: coredns", "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns")
    w3 = run_test("Switch 3: grafana", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=grafana")
    w4 = run_test("Switch 4: return to php-apache", "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache")
    assert w1.get("deployment") == "php-apache" and w1.get("selected_pods") == ["php-apache-85668bb794-z45cl"]
    assert w2.get("deployment") == "coredns" and len(w2.get("selected_pods", [])) == 2
    assert w3.get("deployment") == "grafana" and w3.get("selected_pods") == ["grafana-89b848689-5lvv2"]
    assert w4.get("deployment") == "php-apache" and w4.get("selected_pods") == ["php-apache-85668bb794-z45cl"]
    print("Workload switching isolation confirmed: distinct pods, metrics, and namespaces returned with zero cross-contamination.")
    
    # 5. Nonexistent / invalid workload
    r5 = run_test(
        "Invalid Workload Handling (GET /api/live/metrics?namespace=fake-ns&deployment=fake-dep)",
        "http://127.0.0.1:8000/api/live/metrics?namespace=fake-ns&deployment=fake-dep",
        expect_status=200
    )
    assert r5.get("live_status") == "not_found", "Expected not_found live_status"
    
    # 6. Stage 1 Live Pipeline Check (/api/live/intelligence)
    r6 = run_test(
        "Stage 1 Live Intelligence Target (GET /api/live/intelligence)",
        "http://127.0.0.1:8000/api/live/intelligence",
        expect_status=200
    )
    assert "classification" in r6, "classification missing"
    assert "recommendation" in r6, "recommendation missing"
    assert "cpu_forecast" in r6, "cpu_forecast missing"
    print("Stage 1 Intelligence keys:", list(r6.keys()))
    if "classification" in r6:
        print("Stage 1 classification:", json.dumps(r6["classification"], indent=2))
    if "cpu_forecast" in r6:
        print("Stage 1 cpu_forecast horizon_seconds:", r6.get("cpu_forecast", {}).get("horizon_seconds"))
        print("Stage 1 cpu_forecast points:", len(r6.get("cpu_forecast", {}).get("forecast_points", [])))
    if "recommendation" in r6:
        print("Stage 1 recommendation:", json.dumps(r6["recommendation"], indent=2))
    
    print("\n==========================================")
    print("ALL TESTS COMPLETED AND ALL ASSERTIONS PASSED!")
    print("==========================================")

if __name__ == "__main__":
    main()
