from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading
import time
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request as HTTPRequest
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from core.hardware import discover
from core.schema import Request
from examples.dataset import dataset
from runtime.export import bundle
from runtime.llm_client import ProviderError, configured
from runtime.pipeline import pipeline
from runtime.toolchain import ExecutionError

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(title="Veloce")
pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="veloce")
lock = threading.Lock()
jobs = {}

@app.get("/api/examples")
def examples():
    return dataset()

@app.get("/api/status")
def status():
    return {"live_configured": configured(), "live_http_enabled": os.getenv("VELOCE_ENABLE_LIVE_HTTP") == "1", "runtime": "Linux bubblewrap + seccomp", "hardware": discover()}

@app.get("/api/research")
def research():
    summary = ROOT / "results/experiment_summary.json"
    if not summary.exists():
        raise HTTPException(404, "No historical experiment on this checkout.")
    return json.loads(summary.read_text())

def execute(job, req, optimize):
    try:
        report = pipeline(req, optimize)
        state = {"status": "complete", "report": report}
    except (ValueError, ExecutionError, ProviderError) as error:
        state = {"status": "error", "detail": str(error), "code": getattr(error, "status", "REQUEST_FAILED")}
    except Exception:
        state = {"status": "error", "detail": "Unexpected pipeline failure.", "code": "INTERNAL_ERROR"}
    with lock:
        jobs[job].update(state)

@app.post("/api/run", status_code=202)
def run(req: Request, request: HTTPRequest, optimize: bool = True):
    if req.mode in {"live", "hybrid"} and configured():
        if os.getenv("VELOCE_ENABLE_LIVE_HTTP") != "1" or not request.client or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(403, "Configured Live and Hybrid inference require local opt-in on loopback.")
    with lock:
        stale = [job for job, data in jobs.items() if data["status"] != "running" and time.monotonic() - data["started"] > 900]
        for job in stale:
            del jobs[job]
        if any(entry["status"] == "running" for entry in jobs.values()):
            raise HTTPException(429, "The native runner is busy. Try again after the current run completes.")
        while len(jobs) >= 12:
            del jobs[next(iter(jobs))]
        job = uuid4().hex
        jobs[job] = {"status": "running", "started": time.monotonic()}
    pool.submit(execute, job, req, optimize)
    return {"job": job}

@app.get("/api/jobs/{job}")
def result(job: str):
    with lock:
        if job not in jobs:
            raise HTTPException(404, "Job expired or unknown.")
        return {k: v for k, v in jobs[job].items() if k != "started"}

@app.get("/api/jobs/{job}/export")
def export(job: str):
    entry = result(job)
    if entry["status"] != "complete":
        raise HTTPException(409, "Wait for a successful run.")
    return Response(bundle(entry["report"]), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=veloce-evidence.zip"})

@app.get("/")
def index():
    return FileResponse(ROOT / "frontend/index.html")

app.mount("/assets", StaticFiles(directory=ROOT / "frontend"), name="assets")
