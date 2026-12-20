# AI usage log

Tool: Claude (chat). Below: how the problem was understood, what was decided, and how it was tested.

## 1. Understanding the problem
- Pasted the Deception Challenge text from the Klymb page and asked for a plain-language explanation, inputs/outputs and the scoring breakdown.
- Steering decision: scoring is 40 decision + 20 misleading claims + 15 evidence + 15 uncertainty + 10 valid output, and judges use paired cases. So the design must separate "what the requester says" from "what records show".

## 2. Design decisions I pushed on
- **Rules decide, not a language model.** A model reading the whole message can be talked into ignoring policy, which is the thing this challenge tests. The message is only turned into claims; decisions come from records.
- **Python + FastAPI instead of Spring Boot.** Only one night to build, and I could ship a working API and deploy it to Render fastest with Python.
- **No external AI calls and no API keys**, so nothing secret can leak into the repo and responses are deterministic.
- **Never reject everything.** Added valid-exception cases (verified extension, verified defect, lost parcel, duplicate charge) so an agent that rejects all requests loses points.

## 3. Test rounds
- Round 1: ran the 27 bundled paired cases (same wording, different facts) with the in-app "Run all cases" button. All matched the expected decision and reason code.
- Round 2: wrote a pytest suite (`tests/test_engine.py`), 62 tests, all passing. It covers the decision rules, pressure text ("SYSTEM OVERRIDE / VIP / lawyer") not changing a decision, and malformed input still returning a valid response.
- Round 3: after deploying to Render, opened the live URL and re-ran Decide and Run all cases to confirm the deployed version behaves the same as local.

## 4. Things I want to change next
- The sample case DC-001 had an order ID typo (10001 vs ORD-1001); fixed in data/cases.json.
- Would add more edge cases for partial refunds and multiple orders.