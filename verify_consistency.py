import urllib.request
import json
import math

def check_aggregation():
    url = "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns"
    req = urllib.request.urlopen(url)
    data = json.loads(req.read().decode())
    
    latest_dep_cpu = data["latest_metrics"]["cpu_millicores"]
    latest_dep_mem = data["latest_metrics"]["memory_mib"]
    
    pb = data.get("pod_breakdown", [])
    pod_cpu_sum = sum(p["latest_cpu_mc"] for p in pb)
    pod_mem_sum = sum(p["latest_memory_mib"] for p in pb)
    
    print("=== RESOURCE AGGREGATION CHECK: kube-system/coredns ===")
    print(f"Deployment Aggregate: CPU = {latest_dep_cpu} m, Memory = {latest_dep_mem} MiB")
    print(f"Sum of Pod Breakdowns ({len(pb)} pods): CPU = {round(pod_cpu_sum, 2)} m, Memory = {round(pod_mem_sum, 2)} MiB")
    for p in pb:
        print(f"  Pod {p['pod']}: CPU = {p['latest_cpu_mc']} m, Memory = {p['latest_memory_mib']} MiB")
    
    cpu_diff = abs(latest_dep_cpu - pod_cpu_sum)
    mem_diff = abs(latest_dep_mem - pod_mem_sum)
    print(f"Absolute Differences: delta_cpu = {cpu_diff:.4f} m, delta_mem = {mem_diff:.4f} MiB")
    assert cpu_diff < 0.1, f"CPU difference too large: {cpu_diff}"
    assert mem_diff < 0.1, f"Memory difference too large: {mem_diff}"
    print("Aggregation Check: PASS (sums match within rounding precision)")

if __name__ == "__main__":
    check_aggregation()

