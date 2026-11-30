import urllib.request
import json
import subprocess
import sys

def check_all():
    print("=== FINAL REGRESSION CHECKS ===")
    
    # 1. /api/live/metrics defaults to PHP-Apache
    r1 = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/api/live/metrics").read().decode())
    print("\n1. Default /api/live/metrics check:")
    print(f"   Deployment: {r1.get('deployment') or r1.get('target_workload')}")
    print(f"   Namespace: {r1.get('namespace')}")
    print(f"   Live status: {r1.get('live_status')}")
    print(f"   Count: {r1.get('count')}")
    print(f"   Latest metrics: {r1.get('latest_metrics')}")
    assert (r1.get('deployment') == 'php-apache' or r1.get('target_workload') == 'php-apache')
    assert r1.get('namespace') == 'default'
    assert r1.get('live_status') == 'connected'
    assert r1.get('count') > 0
    print("   -> PASS: Defaults strictly to PHP-Apache")

    # 2. /api/live/intelligence uses Stage 1 pipeline
    r2 = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/api/live/intelligence").read().decode())
    print("\n2. /api/live/intelligence check:")
    print(f"   Target: {r2.get('target_workload')} in {r2.get('namespace')}")
    print(f"   Model: {r2.get('classification', {}).get('model')}")
    print(f"   Classification: {r2.get('classification', {}).get('predicted_pattern')}")
    print(f"   CPU Forecast Horizon: {r2.get('cpu_forecast', {}).get('horizon_seconds')}s")
    print(f"   Action: {r2.get('recommendation', {}).get('action')}")
    print(f"   Recommended: {r2.get('recommendation', {}).get('recommended')}")
    assert r2.get('target_workload') == 'php-apache'
    assert r2.get('namespace') == 'default'
    assert r2.get('classification', {}).get('predicted_pattern') is not None
    assert r2.get('recommendation', {}).get('action') is not None
    print("   -> PASS: Uses original Stage 1 pipeline")

    # 3. Workload-specific telemetry for CoreDNS and Grafana
    r_core = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns").read().decode())
    print("\n3a. Workload-specific telemetry (coredns):")
    print(f"   Deployment: {r_core.get('deployment')}, Pods ({r_core.get('pod_count')}): {r_core.get('selected_pods')}")
    print(f"   Aggregate: CPU = {r_core.get('latest_metrics', {}).get('cpu_millicores')}m, Mem = {r_core.get('latest_metrics', {}).get('memory_mib')}MiB")
    print(f"   Pod breakdown: {r_core.get('pod_breakdown')}")
    assert r_core.get('deployment') == 'coredns'
    assert r_core.get('pod_count') == 2
    assert len(r_core.get('pod_breakdown', [])) == 2
    print("   -> PASS: CoreDNS telemetry correct")

    r_graf = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=grafana").read().decode())
    print("\n3b. Workload-specific telemetry (grafana):")
    print(f"   Deployment: {r_graf.get('deployment')}, Pods ({r_graf.get('pod_count')}): {r_graf.get('selected_pods')}")
    print(f"   Aggregate: CPU = {r_graf.get('latest_metrics', {}).get('cpu_millicores')}m, Mem = {r_graf.get('latest_metrics', {}).get('memory_mib')}MiB")
    assert r_graf.get('deployment') == 'grafana'
    assert r_graf.get('pod_count') == 1
    print("   -> PASS: Grafana telemetry correct")

    print("\n=== ALL REGRESSION CHECKS PASSED ===")

if __name__ == "__main__":
    check_all()

