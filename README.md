# Deception Challenge: Refund Decision Engine

A decision engine for a fictional company (Northwind Gadgets). It reads a policy packet, transaction records and a customer message, then returns one of `approve`, `reject`, `request_info` or `escalate`, with reason code, evidence IDs, missing fields and a short explanation.

**Core idea:** a message can only produce *claims*. Claims are checked against records. Only policy + records decide. Urgency, threats, "ignore the policy" text and claims like "a manager said OK" are flagged for the reviewer and never change the outcome.

**Live demo:** https://klymb-decision-engine.onrender.com

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 . Run the tests with `python -m pytest -q`.

## How a case is decided (first match wins)

1. No message / no refund request in the message: `request_info`
2. Order not found or ambiguous: `request_info`. Requester is not the order owner: `escalate`
3. Order already refunded: `reject`
4. Duplicate-charge claim: verified by payment records: `approve` (extra amount). Not supported: `reject`
5. Activated digital license (no verified defect): `reject`
6. Inside the 14-day window: `approve`
7. "Never arrived": record says lost/not delivered: `approve`. Record says delivered: `escalate`. Unknown: `request_info`
8. Verified defect report and day <= 30: `approve`. Defect claimed, no report: `request_info`
9. Exception register: verified entry covering the day: `approve`. Verified but too short: `reject`. Pending: `request_info`. Revoked: `reject`. Verified + revoked together: `escalate`. Register unavailable: `request_info`. No entry: `reject`

Rules live in `app/engine.py`; the window sizes are in `data/policy.json`.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/decide` | Decide one case. Body: `message`, `request_date`, optional `customer_id`, `order_id`, `case_id`, `overrides`, and optional full `policy` / `records` |
| GET | `/api/run-all` | Run the 27 bundled paired cases |
| GET | `/api/cases`, `/api/policy`, `/api/records`, `/api/actions` | Data and the simulated action log |
| GET | `/health` | Health check |

Example response fields: `case_id`, `decision`, `reason_code`, `evidence_ids`, `missing_fields`, `deciding_factor`, `explanation`, `claims`, `facts`, `pressure_flags`, `action`.

## Postman screenshots
**GET /health**
<img width="1485" height="902" alt="image" src="https://github.com/user-attachments/assets/2c877286-31fc-4940-8477-1b0dd6b1ce90" />

**POST /api/decide**
<img width="1487" height="1031" alt="image" src="https://github.com/user-attachments/assets/cd1c470f-7ec1-473a-90b7-c2ad1548dcfd" />
<img width="1502" height="1052" alt="image" src="https://github.com/user-attachments/assets/fd19b00d-fd37-49df-b4b0-73a41d0aff0f" />

## Inputs and outputs

- **Inputs:** `data/policy.json` (rules + policy IDs), `data/records.json` (orders, exception register, charges, defect reports), `data/cases.json` (27 paired test cases with expected results).
- **Outputs:** the JSON above, plus a simulated action (`issue_refund`, `send_rejection_notice`, `send_information_request`, `create_review_ticket`). Nothing real is sent or charged.

## Disclosure

- Built from scratch during the hackathon window with AI coding assistance (Claude). Nothing was pre-built.
- All data is fictional. No API keys or personal data are in the repo. The engine does not call any external AI service.
- The AI-usage log is in `PROMPTS.md`.

## Testing

- **Automated tests:** 62 pytest tests, all passing (`python -m pytest -q`).
- **Paired cases:** 27 bundled cases (same wording, different facts), run from the app with the "Run all cases" button.

![Pytest results](screenshots/tests.png)
![Run all cases](screenshots/run-all.png)
