"""The NovaBank API: login, chat with the intake agent, run the workflow, human review.

Development login is a simple signed-in-name token. A hosted deployment replaces `authenticate`
with Cognito JWT verification; nothing else in this file changes.
"""
import json
import os
import threading
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..core import config
from ..core.agent_clients import get_agent_client
from ..core.controls import get_controls
from ..core.memory import get_memory
from ..core.metrics import get_metrics, publish_application, start_heartbeat
from ..core.notify import build_notice, get_notifier
from ..core.telemetry import log, new_trace_id
from ..core.workflow import ZERO_USAGE
from .store import Store

STATIC = Path(__file__).parent / "static"
UNDERWRITERS = {"U-2001": "Dana Whitfield"}
OPERATORS = {"O-3001": "Sam Rivera"}  # the platform engineer: sees how the system runs, cannot decide applications

# What a customer sees, in plain words. Never the agents, the traces or a model-written letter.
# status -> (label, message). The message is a fixed template; the underwriter's own note is added to it.
CUSTOMER_STATUS = {
    "PROCESSING": ("Checking", "We are checking your application."),
    "PENDING_REVIEW": ("With an underwriter",
                       "Your application is with an underwriter. We will tell you the outcome as soon as it is decided."),
    "NEEDS_DOCUMENTS": ("Documents needed",
                        "We could not verify one of your documents. Please send an updated identity document or payslip."),
    "APPROVED": ("Approved", "Good news: your application is approved."),
    "REJECTED": ("Not approved", "We are sorry, we can't approve your application."),
    "RETURNED": ("More information needed", "We need a little more information to finish your application."),
}
RECEIVED_MESSAGE = ("Thank you for applying. Your application {id} has been received and an underwriter will review it "
                    "personally. You can follow it under My applications.")
MAX_APPLICATIONS_PER_HOUR = int(os.environ.get("NOVABANK_MAX_APPS_PER_HOUR", "10"))
PRICE_IN_1K = float(os.environ.get("NOVABANK_PRICE_IN_PER_1K", "0.00006"))    # illustrative, set your model's rate
PRICE_OUT_1K = float(os.environ.get("NOVABANK_PRICE_OUT_PER_1K", "0.00024"))  # illustrative, set your model's rate


def customers():
    with open(config.DATA_DIR / "customers" / "credit_profiles.json", encoding="utf-8") as f:
        return {cid: {"id": cid, "name": p["name"]} for cid, p in json.load(f).items()}


def authenticate(request):
    """Returns {"id","name","role"} or None. Token format in development: 'dev:<user id>'."""
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token.startswith("dev:"):
        return None
    uid = token[4:]
    if uid in UNDERWRITERS:
        return {"id": uid, "name": UNDERWRITERS[uid], "role": "underwriter"}
    if uid in OPERATORS:
        return {"id": uid, "name": OPERATORS[uid], "role": "operator"}
    c = customers().get(uid)
    return {**c, "role": "customer"} if c else None


def estimate_cost(usage):
    return round(usage["inputTokens"] / 1000 * PRICE_IN_1K + usage["outputTokens"] / 1000 * PRICE_OUT_1K, 6)


def manual_review_result(reason, trace_id):
    """What a customer's application looks like when automation is paused or has failed: straight to a human."""
    letter = ("Thank you for applying. Your application has been received and an underwriter "
              "will review it personally. We will contact you with the outcome.")
    return {"trace_id": trace_id, "recommendation": "REFER_TO_HUMAN", "reasons": [reason], "letter": letter,
            "guard_override": False, "results": {}, "stages": [], "trace": [], "usage": dict(ZERO_USAGE),
            "elapsed_ms": 0, "degraded": True}


def create_app(store=None, agents=None, memory=None, controls=None, metrics=None, notifier=None):
    store = store or Store(os.environ.get("NOVABANK_DB", "novabank.db"))
    memory = memory or get_memory()
    controls = controls or get_controls()
    metrics = metrics or get_metrics()
    notifier = notifier or get_notifier()
    drafts, drafts_lock = {}, threading.Lock()
    state = {"agents": agents}

    def client():
        if state["agents"] is None:
            state["agents"] = get_agent_client()
        return state["agents"]

    def need(request, *roles):
        user = authenticate(request)
        if not user:
            return None, JSONResponse({"error": "not signed in"}, status_code=401)
        if roles and user["role"] not in roles:
            return None, JSONResponse({"error": "not allowed"}, status_code=403)
        return user, None

    async def index(_):
        return FileResponse(STATIC / "index.html")

    async def favicon(_):
        return Response(status_code=204)

    async def health(_):
        return JSONResponse({"status": "ok"})

    async def login_options(_):
        return JSONResponse({"customers": list(customers().values()),
                             "underwriters": [{"id": k, "name": v} for k, v in UNDERWRITERS.items()],
                             "operators": [{"id": k, "name": v} for k, v in OPERATORS.items()]})

    async def me(request):
        user, err = need(request)
        return err or JSONResponse(user)

    def customer_view(row):
        """What a customer may see of their own application: plain status, a fixed message, the underwriter's note."""
        label, message = CUSTOMER_STATUS.get(row["status"], ("Checking", "We are checking your application."))
        a = row["application"] or {}
        review = row.get("review") or {}
        return {"id": row["id"], "created": row["created"], "status": row["status"], "status_label": label,
                "message": message, "note": review.get("note") or "" if row["status"] in ("APPROVED", "REJECTED", "RETURNED") else "",
                "product": a.get("product"), "amount": a.get("amount"), "term_months": a.get("term_months"),
                "can_reply": row["status"] == "RETURNED", "replies": [r["text"] for r in row.get("replies", [])]}

    def public(row, user):
        """What the caller is allowed to see of an application. Staff see everything; a customer sees the plain view."""
        return customer_view(row) if user["role"] == "customer" else row

    def tell_customer(row, status):
        """Email notice through SNS. A failed notice is logged and never blocks the work."""
        label, message = CUSTOMER_STATUS[status]
        try:
            subject, body = build_notice(row["customer_name"], row["id"], status, message)
            notifier.send(subject, body)
        except Exception as exc:
            log("notice_failed", application_id=row["id"], error=str(exc)[:200])

    async def chat(request):
        user, err = need(request, "customer")
        if err:
            return err
        body = await request.json()
        message = (body.get("message") or "").strip()
        session = body.get("session_id") or "default"
        if not message or len(message) > 2000:
            return JSONResponse({"error": "message must be 1 to 2000 characters"}, status_code=400)
        ctl = controls.get()
        if user["id"] in ctl["blocked_customers"]:
            metrics.put("BlockedRequests", 1)
            log("customer_blocked", user=user["id"])
            return JSONResponse({"error": "Your access is suspended. Please contact support."}, status_code=403)
        trace_id = new_trace_id()
        key = (user["id"], session)
        with drafts_lock:
            known = dict(drafts.get(key, {}))
        memory.add(user["id"], session, "user", message)
        try:
            intake = client().invoke("intake", {"message": message, "known": known, "customer_id": user["id"]}, trace_id)
            metrics.put("ChatErrors", 0)
        except Exception as exc:  # the front door agent is unavailable: say so honestly and make it measurable
            log("chat_failed", trace_id=trace_id, user=user["id"], error=str(exc)[:300])
            metrics.put("ChatErrors", 1)
            return JSONResponse({"error": "The assistant is unavailable right now. Please try again shortly.",
                                 "trace_id": trace_id}, status_code=503)
        out = intake["output"]
        if out["status"] == "BLOCKED":  # the guardrail stopped an attack on the front door
            metrics.put("InjectionAttempt", 1, dims={"CustomerId": user["id"]})
        reply, response = out["reply"], {"trace_id": trace_id, "status": out["status"]}
        with drafts_lock:
            drafts[key] = out["application"] if out["status"] == "NEED_INFO" else {}
        if out["status"] == "READY":
            if store.count_recent(user["id"], 3600) >= min(MAX_APPLICATIONS_PER_HOUR, ctl["max_apps_per_hour"]):
                metrics.put("RateLimited", 1)
                return JSONResponse({"error": "too many applications this hour, please try later"}, status_code=429)
            application = out["application"]
            app_id = store.create(user, application)
            if not ctl["workflow_enabled"]:
                result = manual_review_result("Automated checks are paused by an operator.", trace_id)
                metrics.put("DegradedApplications", 1)
            else:
                try:
                    result = client().invoke("coordinator", {"application": application, "customer": user,
                                                             "application_id": app_id, "faults": ctl["faults"]}, trace_id)
                    metrics.put("WorkflowErrors", 0)
                except Exception as exc:  # never leave a customer with an error page: hand to a human
                    log("workflow_failed", trace_id=trace_id, application_id=app_id, error=str(exc)[:300])
                    metrics.put("WorkflowErrors", 1)
                    result = manual_review_result("The agents could not run, so a person must look at this. Reason: " + str(exc)[:160], trace_id)
            result["trace"] = intake["trace"] + result["trace"]
            result["cost_estimate_usd"] = estimate_cost(result["usage"])
            if not result.get("degraded"):
                publish_application(metrics, result, result["cost_estimate_usd"])
            status = "NEEDS_DOCUMENTS" if result["recommendation"] == "NEEDS_DOCUMENTS" else "PENDING_REVIEW"
            store.set_result(app_id, status, result)
            # The customer message is a fixed template, never the model's letter (the underwriter may use the draft).
            reply = CUSTOMER_STATUS[status][1] if status == "NEEDS_DOCUMENTS" else RECEIVED_MESSAGE.format(id=app_id)
            if status == "NEEDS_DOCUMENTS":
                tell_customer(store.get(app_id), status)
            response.update({"application_id": app_id, "application_status": status,
                             "status_label": CUSTOMER_STATUS[status][0]})
        memory.add(user["id"], session, "assistant", reply)
        response["reply"] = reply
        log("chat_done", trace_id=trace_id, user=user["id"], status=out["status"])
        return JSONResponse(response)

    async def get_controls_view(request):
        user, err = need(request, "operator")
        return err or JSONResponse(controls.get())

    async def chat_history(request):
        user, err = need(request, "customer")
        if err:
            return err
        sid = request.query_params.get("session_id", "default")
        return JSONResponse({"messages": memory.recent(user["id"], sid, 50)})

    async def list_applications(request):
        user, err = need(request)
        if err:
            return err
        if user["role"] == "operator":
            rows = store.list()
        elif user["role"] == "underwriter":
            rows = store.list()
        else:
            rows = store.list(customer_id=user["id"])
        return JSONResponse({"applications": [public(r, user) for r in rows]})

    async def get_application(request):
        user, err = need(request)
        if err:
            return err
        row = store.get(request.path_params["app_id"])
        if not row or (user["role"] == "customer" and row["customer_id"] != user["id"]):
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse(public(row, user))

    async def review_queue(request):
        user, err = need(request, "underwriter")
        return err or JSONResponse({"applications": store.list(status="PENDING_REVIEW")})

    async def review(request):
        user, err = need(request, "underwriter")
        if err:
            return err
        body = await request.json()
        decision = body.get("decision")
        if decision not in ("APPROVED", "REJECTED", "RETURNED"):
            return JSONResponse({"error": "decision must be APPROVED, REJECTED or RETURNED"}, status_code=400)
        app_id = request.path_params["app_id"]
        if not store.get(app_id):
            return JSONResponse({"error": "not found"}, status_code=404)
        if not store.review(app_id, user["id"], decision, (body.get("note") or "")[:500]):
            return JSONResponse({"error": "already reviewed or not waiting for review"}, status_code=409)
        log("review_done", application_id=app_id, reviewer=user["id"], decision=decision)
        row = store.get(app_id)
        tell_customer(row, decision)
        return JSONResponse(row)

    async def customer_reply(request):
        user, err = need(request, "customer")
        if err:
            return err
        body = await request.json()
        text = (body.get("message") or "").strip()
        if not text or len(text) > 1000:
            return JSONResponse({"error": "message must be 1 to 1000 characters"}, status_code=400)
        if not store.add_reply(request.path_params["app_id"], user["id"], text):
            return JSONResponse({"error": "this application is not waiting for more information"}, status_code=409)
        log("customer_replied", application_id=request.path_params["app_id"], user=user["id"])
        return JSONResponse(customer_view(store.get(request.path_params["app_id"])))

    routes = [
        Route("/", index), Route("/favicon.ico", favicon), Route("/api/health", health), Route("/api/login-options", login_options),
        Route("/api/me", me), Route("/api/chat", chat, methods=["POST"]),
        Route("/api/chat/history", chat_history), Route("/api/controls", get_controls_view),
        Route("/api/applications", list_applications), Route("/api/applications/{app_id}", get_application),
        Route("/api/review-queue", review_queue),
        Route("/api/review/{app_id}", review, methods=["POST"]),
        Route("/api/applications/{app_id}/reply", customer_reply, methods=["POST"]),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ]
    return Starlette(routes=routes)


def main():
    import uvicorn
    start_heartbeat(get_metrics())
    uvicorn.run(create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
