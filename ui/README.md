# K8sight UI - first increment (layout + Overview + backend for all 8 pages)

## What this is
A real FastAPI backend that reads your actual K8sight artifacts (no fake
data, no second recommendation engine), plus a React frontend with the
full K8SIGHT sidebar navigation. Two pages are fully built: **Overview**
(reads /api/overview) and **System** (reads /api/system, which does a
real file-existence check). The other six pages (Cluster, Workloads,
Monitoring, Dataset, ML Analysis, Right-Sizing) are wired into routing
and show which backend endpoint they'll use next - their endpoints
already work (tested below), only their page UI is the next increment.

## 1. Point the backend at your real project
Edit `backend/config.py` if `~/k8sight-locust` isn't your actual path, or
just set an environment variable when you run it (see below). This is the
ONE place the whole backend reads paths from.

## 2. Run the backend
```bash
cd backend
pip install fastapi uvicorn
K8SIGHT_DATA_DIR=$HOME/k8sight-locust uvicorn main:app --reload --port 8000
```
Check it's really reading your data:
```bash
curl http://localhost:8000/api/health
curl http://localhost:8000/api/dataset
```
If `/api/dataset` returns `"available": false`, the path in
K8SIGHT_DATA_DIR is wrong - fix it before touching the frontend.

## 3. Run the frontend
```bash
cd frontend
npm install
cp .env.example .env      # points at http://localhost:8000 by default
npm run dev
```
Open http://localhost:5173

## What's real vs what's next
- Overview and System pages: fully working, reading your real files.
- The other 6 backend endpoints (/api/cluster, /api/workloads,
  /api/monitoring, /api/dataset, /api/ml/classification,
  /api/ml/forecasting, /api/rightsizing) are implemented and tested
  (see the conversation this was built in) - only their React pages are
  placeholders right now, each telling you exactly which endpoint feeds it.
- Kubernetes/Prometheus are NOT live - every value sourced from them is
  labelled "static" or "pending", never "live", per the project's own rule.

## Next increment
Build out Dataset, ML Analysis, and Right-Sizing pages (they have the
most interesting real data), then Cluster/Workloads/Monitoring.
