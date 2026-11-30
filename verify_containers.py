import urllib.request
import urllib.error
import json

def test_container_validation():
    print("\n=== CONTAINER IDENTITY VALIDATION CHECKS ===")
    
    # 1. Valid container name for php-apache
    url_valid = "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache&container=hpa-example"
    req = urllib.request.urlopen(url_valid)
    d_valid = json.loads(req.read().decode())
    print("1. Valid Container (hpa-example):")
    print(f"   Status: {d_valid.get('live_status')}, Available: {d_valid.get('available')}, Count: {d_valid.get('count')}")
    assert d_valid.get("live_status") == "connected"
    assert d_valid.get("container") == "hpa-example"
    
    # 2. Invalid container name for php-apache (attempting cross-container or non-existent name)
    url_invalid = "http://127.0.0.1:8000/api/live/metrics?namespace=default&deployment=php-apache&container=coredns"
    req = urllib.request.urlopen(url_invalid)
    d_invalid = json.loads(req.read().decode())
    print("2. Invalid Container for Workload (container=coredns on php-apache):")
    print(f"   Status: {d_invalid.get('live_status')}, Available: {d_invalid.get('available')}")
    print(f"   Reason: {d_invalid.get('reason')}")
    assert d_invalid.get("live_status") == "invalid_container"
    assert "does not belong to deployment" in d_invalid.get("reason", "")
    
    # 3. Omitted container on multi-container / single-container workload
    url_omitted = "http://127.0.0.1:8000/api/live/metrics?namespace=kube-system&deployment=coredns"
    req = urllib.request.urlopen(url_omitted)
    d_omitted = json.loads(req.read().decode())
    print("3. Omitted Container for Multi-Replica Workload (coredns):")
    print(f"   Status: {d_omitted.get('live_status')}, Container: {d_omitted.get('container')}, Containers: {d_omitted.get('container_names')}")
    assert d_omitted.get("live_status") == "connected"
    assert "coredns" in d_omitted.get("container_names", [])

if __name__ == "__main__":
    test_container_validation()

