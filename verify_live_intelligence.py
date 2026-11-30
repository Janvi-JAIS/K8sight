#!/usr/bin/env python3
"""
Live Cluster Integration Verification for Phase 2.5 Step 1.
Queries:
  1. Default: GET /api/live/intelligence (PHP-Apache reference path)
  2. Grafana: GET /api/live/intelligence?namespace=default&deployment=grafana
  3. CoreDNS: GET /api/live/intelligence?namespace=kube-system&deployment=coredns&container=coredns
"""

import urllib.request
import json
import sys

BASE_URL = "http://127.0.0.1:8000"

def query_endpoint(name, url):
    print("=" * 70)
    print(f"QUERY: {name}")
    print(f"URL: {url}")
    print("-" * 70)
    try:
        req = urllib.request.urlopen(url, timeout=30)
        data = json.loads(req.read().decode("utf-8"))
        print(f"HTTP Status: {req.status}")
        print(f"available: {data.get('available')}")
        print(f"live_status: {data.get('live_status')}")
        print(f"target_workload: {data.get('target_workload')}")
        print(f"namespace: {data.get('namespace')}")
        print(f"container: {data.get('container')}")
        print(f"pod_count: {data.get('pod_count')}")
        print(f"ready_pod_count: {data.get('ready_pod_count')}")
        print(f"validation_status: {data.get('validation_status')}")
        print(f"advisory_notice: {data.get('advisory_notice')}")
        if data.get("reason"):
            print(f"reason: {data.get('reason')}")
        if data.get("pod_diagnostics"):
            print("pod_diagnostics:")
            for p in data["pod_diagnostics"]:
                print(f"  - pod: {p.get('pod')}, ready: {p.get('ready')}, samples: {p.get('sample_count')}, needed: {p.get('samples_needed')}, latest_cpu: {p.get('latest_cpu_mc')}m, latest_mem: {p.get('latest_mem_mib')}MiB")
        if data.get("recommendation"):
            rec = data["recommendation"]
            print("recommendation:")
            print(f"  engine: {rec.get('engine')}")
            print(f"  cpu_request_mc: {rec.get('recommended_cpu_request_mc')}m")
            print(f"  cpu_limit_mc: {rec.get('recommended_cpu_limit_mc')}m")
            print(f"  mem_request_mib: {rec.get('recommended_memory_request_mib')}MiB")
            print(f"  mem_limit_mib: {rec.get('recommended_memory_limit_mib')}MiB")
            print(f"  risk_level: {rec.get('risk_level')}")
            if "baseline" in rec:
                print(f"  baseline: configured={rec['baseline'].get('configured')}, cpu_request={rec['baseline'].get('cpu_request_mc')}m, mem_request={rec['baseline'].get('memory_request_mib')}MiB")
        else:
            print("recommendation: None (Withheld)")
        if data.get("classification"):
            print(f"classification: {data.get('classification')}")
        if data.get("divergence_warnings"):
            print(f"divergence_warnings: {data.get('divergence_warnings')}")
        return data
    except Exception as e:
        print(f"ERROR: {e}")
        return None

if __name__ == "__main__":
    print("\n================ LIVE CLUSTER INTEGRATION VERIFICATION ================")
    # 1. PHP-Apache (default)
    p1 = query_endpoint("PHP-Apache (Default Reference Workload)", f"{BASE_URL}/api/live/intelligence")
    
    # 2. Grafana
    p2 = query_endpoint("Grafana (Default Namespace, Single-Container)", f"{BASE_URL}/api/live/intelligence?namespace=default&deployment=grafana")
    
    # 3. CoreDNS
    p3 = query_endpoint("CoreDNS (kube-system Namespace, 2 Replicas, Multi-Container/Explicit)", f"{BASE_URL}/api/live/intelligence?namespace=kube-system&deployment=coredns&container=coredns")
    
    print("\n" + "=" * 70)
    print("ALL LIVE QUERIES EXECUTED")
    print("=" * 70)

