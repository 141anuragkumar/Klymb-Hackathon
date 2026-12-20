from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from . import engine

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="Deception Challenge: Decision Engine")


@app.get("/")
def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "engine": "rules-v1"}


@app.post("/api/decide")
async def decide(request: Request):
    try:
        body = await request.json()
    except Exception:  # bad or empty JSON still gets a valid, structured answer
        return JSONResponse(status_code=400, content={
            "case_id": "CASE-ADHOC", "decision": "request_info", "reason_code": "INVALID_REQUEST_BODY",
            "evidence_ids": [], "missing_fields": ["valid_json_body"],
            "deciding_factor": "The request body was not valid JSON.",
            "explanation": "Send a JSON object with at least a message, and ideally customer_id, order_id and request_date."})
    if not isinstance(body, dict):
        body = {}
    return engine.decide_safe(body)


@app.get("/api/cases")
def cases():
    return engine.load_cases()


@app.get("/api/policy")
def policy():
    return engine.load_policy()


@app.get("/api/records")
def records():
    return engine.load_records()


@app.get("/api/run-all")
def run_all():
    return engine.run_all()


@app.get("/api/actions")
def actions():
    return list(reversed(engine.ACTION_LOG))
