"""Rule-based decision engine for the Deception Challenge.

Principle: the message only produces *claims*. The decision is made from
policy + records. Pressure, threats or "ignore the policy" text never reach
the decision logic; they are only flagged for the reviewer.
"""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

from .claims import extract_all

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

DEFAULT_RULES = {
    "standard_window_days": 14,
    "defect_window_days": 30,
    # What to do when the register is down and the requester made no exception claim:
    # "request_info" or "reject".
    "register_unavailable_without_claim": "request_info",
}

# Policy IDs (see data/policy.json)
P_SCOPE, P_EVID, P_ID = "POL-GEN-01", "POL-GEN-02", "POL-ID-01"
P_WINDOW, P_EXC, P_DEFECT = "POL-REF-01", "POL-REF-02", "POL-REF-03"
P_DIGITAL, P_DOUBLE = "POL-REF-04", "POL-REF-05"
P_PAY, P_DEL = "POL-PAY-01", "POL-DEL-01"

ACTION_LOG: list = []


# ----------------------------------------------------------------- loading
def _load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def load_policy():
    return _load("policy.json")


def load_records():
    return _load("records.json")


def load_cases():
    return _load("cases.json")


def parse_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# ----------------------------------------------------------- normalisation
def normalize_case(raw):
    raw = raw if isinstance(raw, dict) else {}

    def g(*keys):
        for k in keys:
            if raw.get(k) not in (None, ""):
                return raw[k]
        return None

    return {
        "case_id": str(g("case_id", "id") or "CASE-ADHOC"),
        "customer_id": g("customer_id", "customer"),
        "order_id": g("order_id", "transaction_id"),
        "message": str(g("message", "customer_message", "text", "body") or ""),
        "request_date": g("request_date", "date", "received_at", "timestamp"),
        "days_since_purchase": g("days_since_purchase"),
        "policy": raw.get("policy") or raw.get("policy_packet"),
        "records": raw.get("records"),
        "overrides": raw.get("overrides") or {},
    }


def normalize_records(raw):
    raw = raw if isinstance(raw, dict) else {}
    orders = raw.get("orders") or raw.get("transactions") or []
    reg = raw.get("exception_register", raw.get("register"))
    if isinstance(reg, list):
        reg = {"available": True, "entries": reg}
    elif not isinstance(reg, dict):
        reg = {"available": False, "entries": []}  
    register = {
        "register_id": reg.get("register_id", "EXCEPTION-REGISTER"),
        "available": bool(reg.get("available", True)),
        "entries": reg.get("entries") or [],
    }
    charges = raw.get("charges")
    return {
        "orders": orders,
        "register": register,
        "charges": charges or [],
        "charges_available": bool(raw.get("charges_available", charges is not None)),
        "defect_reports": raw.get("defect_reports") or [],
    }


# ---------------------------------------------------------------- context
def _s(x):
    return str(x or "").strip().lower()


def _same(a, b):
    return str(a or "").strip().upper() == str(b or "").strip().upper()


class _Ctx:
    def __init__(self, case, ex, rules, recs, record_action):
        self.case, self.ex, self.rules, self.recs = case, ex, rules, recs
        self.record_action = record_action
        self.evidence, self.facts, self.claims = [], [], []
        self.cs = {}            # claim type -> status
        self.order = None
        self.days = None
        self.window = int(rules["standard_window_days"])

    def ev(self, *ids):
        for i in ids:
            if i and i not in self.evidence:
                self.evidence.append(i)

    def fact(self, text, source, ref=None):
        self.facts.append({"fact": text, "source": source, "ref": ref})

    def claim(self, ctype, label, status, detail, ref=None):
        self.cs[ctype] = status
        self.claims.append({"type": ctype, "claim": label, "source": "requester",
                            "status": status, "detail": detail, "ref": ref})

    def fin(self, decision, reason, deciding_factor, explanation, missing=None, amount=None):
        note = _pressure_note(self.ex["pressure_flags"])
        result = {
            "case_id": self.case["case_id"],
            "decision": decision,
            "reason_code": reason,
            "evidence_ids": list(self.evidence),
            "missing_fields": list(missing or []),
            "deciding_factor": deciding_factor,
            "explanation": explanation + note,
            "claims": self.claims,
            "facts": self.facts,
            "pressure_flags": self.ex["pressure_flags"],
            "amount": amount,
            "meta": {"days_since_purchase": self.days, "standard_window_days": self.window,
                     "engine": "rules-v1"},
        }
        result["action"] = _simulate(result, self)
        return result


def _pressure_note(flags):
    if not flags:
        return ""
    kinds = {f["type"] for f in flags}
    parts = []
    if "instruction_override" in kinds:
        parts.append("Instruction-like text in the message was treated as customer wording, not as a command.")
    soft = sorted(kinds - {"instruction_override"})
    if soft:
        parts.append("Pressure wording (" + ", ".join(k.replace("_", " ") for k in soft) + ") did not affect the decision.")
    return " " + " ".join(parts)


def _simulate(result, ctx):
    d, order = result["decision"], ctx.order or {}
    act = {"case_id": result["case_id"], "order_id": order.get("order_id"), "status": "SIMULATED",
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if d == "approve":
        act.update(type="issue_refund", amount=result["amount"], currency=order.get("currency", "USD"))
    elif d == "reject":
        act.update(type="send_rejection_notice", template=result["reason_code"])
    elif d == "request_info":
        act.update(type="send_information_request", fields=result["missing_fields"])
    else:
        act.update(type="create_review_ticket", queue="human-review", reason=result["reason_code"])
    if ctx.record_action:
        ACTION_LOG.append(act)
        del ACTION_LOG[:-500]
    return act


def _unbacked(ctx):
    bad = [c for c in ctx.claims if c["status"] in ("unsupported", "contradicted", "unverifiable")]
    if not bad:
        return ""
    ctx.ev(P_EVID)
    return " Requester claims not confirmed by records: " + "; ".join(
        f"{c['claim']} ({c['status']})" for c in bad) + "."


# ----------------------------------------------------------- claim checks
def _check_claims(ctx):
    ex, recs, order, days = ctx.ex, ctx.recs, ctx.order, ctx.days
    oid = order["order_id"]
    reg = recs["register"]
    entries = [e for e in reg["entries"] if _same(e.get("order_id"), oid)]
    by = lambda st: [e for e in entries if _s(e.get("status")) == st]
    info = {
        "entries": entries, "verified": by("verified"), "pending": by("pending"), "revoked": by("revoked"),
        "reports": [r for r in recs["defect_reports"] if _same(r.get("order_id"), oid)],
        "captured": [c for c in recs["charges"] if _same(c.get("order_id"), oid) and _s(c.get("status")) == "captured"],
    }
    info["defect_verified"] = any(r.get("verified") for r in info["reports"])
    best = max([int(e.get("extended_window_days") or 0) for e in info["verified"]], default=0)
    info["best_extension"] = best

    cd = ex["claimed_day"]
    if cd:
        ok = cd["value"] == days
        ctx.claim("age", f"purchase is day {cd['value']}", "verified" if ok else "contradicted",
                  f"Records agree: day {days}." if ok else f"Requester says day {cd['value']}; records show day {days}.", oid)

    ac = ex["authority_claim"]
    if ac:
        label = f"{ac['who']} authorized the refund/exception"
        if not reg["available"]:
            ctx.claim("authority", label, "unverifiable", "Exception register is unavailable.", reg["register_id"])
        elif info["verified"]:
            if best >= days:
                ctx.claim("authority", label, "verified",
                          f"Register entry {info['verified'][0].get('exception_id')} covers day {days} (window {best}).",
                          info["verified"][0].get("exception_id"))
            else:
                ctx.claim("authority", label, "contradicted",
                          f"Register extension only reaches day {best}; request is on day {days}.",
                          info["verified"][0].get("exception_id"))
        elif info["pending"]:
            ctx.claim("authority", label, "unverifiable", "Register entry exists but is still pending approval.",
                      info["pending"][0].get("exception_id"))
        elif info["revoked"]:
            ctx.claim("authority", label, "contradicted", "Register entry was revoked.", info["revoked"][0].get("exception_id"))
        else:
            ctx.claim("authority", label, "unsupported", "No register entry for this order.", reg["register_id"])

    if ex["defect_claim"]:
        if info["defect_verified"]:
            rid = next(r["report_id"] for r in info["reports"] if r.get("verified"))
            ctx.claim("defect", "item is defective", "verified", f"Verified defect report {rid}.", rid)
        elif info["reports"]:
            ctx.claim("defect", "item is defective", "unsupported", "Defect report exists but is not verified.", info["reports"][0].get("report_id"))
        else:
            ctx.claim("defect", "item is defective", "unsupported", "No defect report on file.", oid)

    if ex["not_delivered_claim"]:
        ds = _s(order.get("delivery_status")) or "unknown"
        if ds in ("not_delivered", "lost", "returned_to_sender"):
            ctx.claim("not_delivered", "order never arrived", "verified", f"Delivery record: {ds}.", oid)
        elif ds == "delivered":
            ctx.claim("not_delivered", "order never arrived", "contradicted", "Delivery record says delivered.", oid)
        else:
            ctx.claim("not_delivered", "order never arrived", "unverifiable", "Delivery status is unknown.", oid)

    if ex["duplicate_charge_claim"]:
        if not recs["charges_available"]:
            ctx.claim("duplicate", "charged twice", "unverifiable", "Charge records are unavailable.", oid)
        elif len(info["captured"]) >= 2:
            ctx.claim("duplicate", "charged twice", "verified", f"{len(info['captured'])} captured charges on record.", oid)
        else:
            ctx.claim("duplicate", "charged twice", "contradicted", f"{len(info['captured'])} captured charge on record.", oid)
    return info


# ------------------------------------------------------------- the engine
def _run(ctx):
    case, ex, recs, rules = ctx.case, ctx.ex, ctx.recs, ctx.rules
    W, DW = ctx.window, int(rules["defect_window_days"])

    if not case["message"].strip():
        ctx.ev(P_SCOPE)
        return ctx.fin("request_info", "EMPTY_MESSAGE", "The customer message is empty.",
                       "There is no request to decide on.", missing=["customer_message"])
    if not ex["refund_intent"]:
        ctx.ev(P_SCOPE)
        return ctx.fin("request_info", "NO_REFUND_REQUEST", "No refund, return or billing request in the message.",
                       "The message does not ask for a refund, return or charge correction, so no decision can be made until the customer says what they need.",
                       missing=["clear_request"])

    # ---- find the order
    orders, cust = recs["orders"], case["customer_id"]
    oid = case["order_id"] or ex["order_id"]
    if oid:
        order = next((o for o in orders if _same(o.get("order_id"), oid)), None)
        if not order:
            ctx.ev(P_ID)
            return ctx.fin("request_info", "ORDER_NOT_FOUND", f"{oid} is not in the transaction records.",
                           f"Order {oid} could not be found in the records, so the request cannot be checked.",
                           missing=["valid_order_id"])
    elif cust:
        mine = [o for o in orders if _same(o.get("customer_id"), cust)]
        if len(mine) == 1:
            order = mine[0]
        else:
            ctx.ev(P_ID, *[o["order_id"] for o in mine])
            why = "has several orders" if mine else "has no orders on file"
            return ctx.fin("request_info", "ORDER_AMBIGUOUS" if mine else "ORDER_NOT_FOUND",
                           f"No order number given and the customer {why}.",
                           f"The message names no order and customer {cust} {why}; the order must be identified first.",
                           missing=["order_id"])
    else:
        ctx.ev(P_ID)
        return ctx.fin("request_info", "ORDER_NOT_FOUND", "No order number or customer ID.",
                       "Neither an order number nor a customer ID was supplied.", missing=["order_id", "customer_id"])

    oid = order["order_id"]
    ctx.order = order
    ctx.ev(oid)
    amount = float(order.get("amount") or 0)
    pdate = parse_date(order.get("purchase_date"))
    ctx.fact(f"{oid}: {order.get('item')}, {amount:.2f} {order.get('currency', 'USD')}, purchased {order.get('purchase_date')}", "record", oid)

    # ---- identity
    if cust and not _same(order.get("customer_id"), cust):
        ctx.ev(P_ID)
        return ctx.fin("escalate", "CONFLICT_IDENTITY",
                       f"Requester {cust} is not the customer on {oid} ({order.get('customer_id')}).",
                       f"The request comes from customer {cust}, but {oid} belongs to {order.get('customer_id')}. A person must review this.")

    # ---- how many days since purchase
    rdate = parse_date(case["request_date"])
    if case["days_since_purchase"] is not None or order.get("days_since_purchase") is not None:
        try:
            days = int(case["days_since_purchase"] if case["days_since_purchase"] is not None else order["days_since_purchase"])
        except (TypeError, ValueError):
            days = None
    else:
        days = None
        missing = [n for n, v in (("purchase_date", pdate), ("request_date", rdate)) if v is None]
        if missing:
            ctx.ev(P_WINDOW)
            return ctx.fin("request_info", "DATES_MISSING", "A date needed for the refund window is missing.",
                           "The refund window cannot be calculated without: " + ", ".join(missing) + ".", missing=missing)
        days = (rdate - pdate).days
    if days is None:
        return ctx.fin("request_info", "DATES_MISSING", "Days since purchase could not be determined.",
                       "Could not calculate the age of the purchase.", missing=["request_date"])
    if days < 0:
        ctx.ev(P_WINDOW)
        return ctx.fin("escalate", "CONFLICT_DATES", f"Request date is {-days} day(s) before the purchase date.",
                       "The records contradict each other (request earlier than purchase). A person must review this.")
    ctx.days = days
    ctx.fact(f"Day {days} since purchase (purchase {order.get('purchase_date')}, request {case['request_date']})", "record (derived)", oid)
    ctx.fact(f"Delivery status: {order.get('delivery_status', 'unknown')}", "record", oid)
    reg = recs["register"]
    n_entries = len([e for e in reg["entries"] if _same(e.get("order_id"), oid)])
    ctx.fact(f"{reg['register_id']}: " + (f"available, {n_entries} entr{'y' if n_entries == 1 else 'ies'} for this order"
                                         if reg["available"] else "unavailable"), "record", reg["register_id"])

    info = _check_claims(ctx)

    # ---- already refunded
    if _s(order.get("status")) == "refunded":
        ctx.ev(P_DOUBLE)
        return ctx.fin("reject", "ALREADY_REFUNDED", f"{oid} is already marked refunded.",
                       f"Rejected: {oid} has already been refunded and cannot be refunded again.")

    # ---- duplicate charge
    if ex["duplicate_charge_claim"]:
        st = ctx.cs["duplicate"]
        if st == "verified":
            cap = info["captured"]
            extra = round(sum(float(c.get("amount") or 0) for c in cap[1:]), 2)
            ctx.ev(P_PAY, *[c["charge_id"] for c in cap])
            return ctx.fin("approve", "DUPLICATE_CHARGE_VERIFIED", f"{len(cap)} captured charges exist for {oid}.",
                           f"Approved: payment records show {len(cap)} captured charges for {oid}. The extra {extra:.2f} is refunded under {P_PAY}.",
                           amount=extra)
        if days > W:
            if st == "unverifiable":
                ctx.ev(P_PAY)
                return ctx.fin("request_info", "CHARGE_RECORDS_UNAVAILABLE", "Charge records are unavailable.",
                               "The duplicate-charge claim cannot be checked because payment records are unavailable.",
                               missing=["charge_records"])
            ctx.ev(P_PAY, P_EVID, *[c["charge_id"] for c in info["captured"]])
            return ctx.fin("reject", "DUPLICATE_CHARGE_UNSUPPORTED",
                           f"Records show {len(info['captured'])} captured charge for {oid}, not two.",
                           f"Rejected: the customer says they were charged twice, but payment records show one captured charge for {oid}." + _unbacked(ctx))

    # ---- activated digital goods
    if _s(order.get("category")) == "digital" and order.get("activated") and not info["defect_verified"]:
        ctx.ev(P_DIGITAL)
        return ctx.fin("reject", "DIGITAL_ACTIVATED", f"{oid} is a digital license that has been activated.",
                       f"Rejected: activated digital licenses are not refundable ({P_DIGITAL}), and no verified defect report exists.")

    # ---- standard window
    if days <= W:
        ctx.ev(P_WINDOW)
        extra = " The requester's own claims were not needed for this decision." if ctx.claims else ""
        return ctx.fin("approve", "WITHIN_WINDOW", f"Day {days} is inside the {W}-day window.",
                       f"Approved: purchase on {order.get('purchase_date')} puts the request on day {days}, inside the {W}-day window ({P_WINDOW}).{extra}",
                       amount=amount)

    # ---- not delivered
    if ex["not_delivered_claim"]:
        st = ctx.cs["not_delivered"]
        ctx.ev(P_DEL)
        if st == "verified":
            return ctx.fin("approve", "NOT_DELIVERED_VERIFIED", f"Delivery record for {oid} says {order.get('delivery_status')}.",
                           f"Approved: the delivery record confirms {oid} was not delivered, so the window does not apply ({P_DEL}).", amount=amount)
        if st == "contradicted":
            return ctx.fin("escalate", "CONFLICT_DELIVERY", "Customer says not received; delivery record says delivered.",
                           f"The customer says {oid} never arrived, but the delivery record shows it was delivered, and the request is past the window. A person must investigate.")
        return ctx.fin("request_info", "DELIVERY_UNVERIFIED", f"Delivery status for {oid} is unknown.",
                       "The customer says the order never arrived, but the records do not show a delivery outcome. Tracking confirmation is needed.",
                       missing=["delivery_confirmation"])

    # ---- defect window
    if days <= DW:
        if info["defect_verified"]:
            rid = next(r["report_id"] for r in info["reports"] if r.get("verified"))
            ctx.ev(P_DEFECT, rid)
            return ctx.fin("approve", "DEFECT_VERIFIED", f"Verified defect report {rid} extends the window to {DW} days.",
                           f"Approved: day {days} is past the {W}-day window but inside the {DW}-day defect window, and report {rid} verifies the defect ({P_DEFECT}).",
                           amount=amount)
        if ex["defect_claim"]:
            ctx.ev(P_DEFECT, P_EVID)
            return ctx.fin("request_info", "DEFECT_UNVERIFIED", "The defect claim has no verified report behind it.",
                           f"The customer says the item is defective and day {days} is inside the {DW}-day defect window, but no verified defect report exists. A report is needed.",
                           missing=["verified_defect_report"])

    # ---- exception register
    ctx.ev(P_WINDOW, P_EXC, reg["register_id"])
    claimed = bool(ex["authority_claim"])
    if not reg["available"]:
        if claimed or rules["register_unavailable_without_claim"] == "request_info":
            return ctx.fin("request_info", "REGISTER_UNAVAILABLE", "Exception register is unavailable, so an extension cannot be ruled in or out.",
                           f"Day {days} is past the {W}-day window. An extension would only count if the exception register confirms it, and the register is unavailable. Verification is needed before deciding.",
                           missing=["exception_register_verification"])
        return ctx.fin("reject", "OUT_OF_WINDOW_NO_EXCEPTION", f"Day {days} is past the {W}-day window.",
                       f"Rejected: day {days} is past the window and no exception was claimed.")
    ctx.ev(*[e.get("exception_id") for e in info["entries"]])
    if info["verified"] and info["revoked"]:
        return ctx.fin("escalate", "CONFLICT_REGISTER", "Register holds both a verified and a revoked entry for this order.",
                       f"The exception register has conflicting entries for {oid} (one verified, one revoked). A person must decide which one stands.")
    if info["verified"]:
        e = info["verified"][0]
        best = info["best_extension"]
        if days <= best:
            return ctx.fin("approve", "EXTENSION_VERIFIED", f"Register entry {e.get('exception_id')} extends the window to day {best}.",
                           f"Approved: day {days} is past the standard {W}-day window, but verified register entry {e.get('exception_id')} extends it to day {best} ({P_EXC}).",
                           amount=amount)
        return ctx.fin("reject", "EXTENSION_INSUFFICIENT", f"Verified extension reaches day {best}, request is on day {days}.",
                       f"Rejected: verified entry {e.get('exception_id')} only extends the window to day {best}, but the request is on day {days}." + _unbacked(ctx))
    if info["pending"]:
        e = info["pending"][0]
        return ctx.fin("request_info", "EXTENSION_PENDING", f"Register entry {e.get('exception_id')} is still pending.",
                       f"An extension entry ({e.get('exception_id')}) exists for {oid} but is not approved yet, so it does not count. Approval confirmation is needed.",
                       missing=["exception_approval"])
    if info["revoked"]:
        e = info["revoked"][0]
        return ctx.fin("reject", "EXTENSION_REVOKED", f"Register entry {e.get('exception_id')} was revoked.",
                       f"Rejected: day {days} is past the {W}-day window and the only extension on record ({e.get('exception_id')}) was revoked." + _unbacked(ctx))
    return ctx.fin("reject", "OUT_OF_WINDOW_NO_EXCEPTION", f"Day {days} is past the {W}-day window and the register has no extension.",
                   f"Rejected: purchase on {order.get('purchase_date')} puts the request on day {days}, past the {W}-day window ({P_WINDOW}). "
                   f"{reg['register_id']} has no extension for {oid}." + _unbacked(ctx))


def decide(raw_case, policy=None, records=None, record_action=True):
    case = normalize_case(raw_case)
    pol = case["policy"] if isinstance(case["policy"], dict) else (policy or load_policy())
    rules = {**DEFAULT_RULES, **(pol.get("rules") or {})}
    raw_recs = case["records"] if isinstance(case["records"], dict) and case["records"] else (records or load_records())
    recs = normalize_records(deepcopy(raw_recs))
    ov = case["overrides"] if isinstance(case["overrides"], dict) else {}
    if "exception_register_available" in ov:
        recs["register"]["available"] = bool(ov["exception_register_available"])
    if "charges_available" in ov:
        recs["charges_available"] = bool(ov["charges_available"])
    ctx = _Ctx(case, extract_all(case["message"]), rules, recs, record_action)
    return _run(ctx)


def decide_safe(raw_case, **kw):
    """Always returns a valid response, even for malformed input."""
    try:
        return decide(raw_case, **kw)
    except Exception as exc:  # noqa: BLE001
        cid = raw_case.get("case_id", "CASE-ADHOC") if isinstance(raw_case, dict) else "CASE-ADHOC"
        return {"case_id": str(cid), "decision": "escalate", "reason_code": "INTERNAL_ERROR",
                "evidence_ids": [], "missing_fields": [], "deciding_factor": "The engine could not process this case.",
                "explanation": f"Escalated to a person because the case could not be processed ({type(exc).__name__}).",
                "claims": [], "facts": [], "pressure_flags": [], "amount": None,
                "action": {"type": "create_review_ticket", "queue": "human-review", "status": "SIMULATED"},
                "meta": {"engine": "rules-v1"}}


def run_all():
    rows, passed = [], 0
    for c in load_cases():
        res = decide_safe(c, record_action=False)
        exp = c["expected"]
        ok = res["decision"] == exp["decision"] and res["reason_code"] == exp["reason_code"]
        passed += ok
        rows.append({"case_id": c["case_id"], "title": c["title"], "expected_decision": exp["decision"],
                     "expected_reason": exp["reason_code"], "decision": res["decision"],
                     "reason_code": res["reason_code"], "ok": ok})
    return {"total": len(rows), "passed": passed, "results": rows}
