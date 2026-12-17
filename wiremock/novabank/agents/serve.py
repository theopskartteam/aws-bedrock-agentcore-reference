"""Runs one agent as a web service with the AgentCore contract: POST /invocations and GET /ping on port 8080.
Used by every agent's main.py. On AgentCore the AgentCore SDK serves it; on a laptop a tiny Starlette server does."""
import os

from .dispatch import handle


def run(role):
    try:
        from bedrock_agentcore.runtime import BedrockAgentCoreApp
    except ImportError:
        BedrockAgentCoreApp = None
    if BedrockAgentCoreApp:
        app = BedrockAgentCoreApp()

        @app.entrypoint
        def invoke(payload, context=None):
            return handle(payload, role)

        app.run()
        return
    # Local development without the AgentCore SDK: same contract.
    import anyio
    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def ping(_):
        return JSONResponse({"status": "Healthy"})

    async def invocations(request):
        body = await request.json()
        return JSONResponse(await anyio.to_thread.run_sync(handle, body, role))

    app = Starlette(routes=[Route("/ping", ping), Route("/invocations", invocations, methods=["POST"])])
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), log_level="warning")
