"""
Copyright (c) 2026 Recklight Holdings, LLC. All rights reserved.

MyMyChart Web — FastAPI server for patient health data via Epic SMART on FHIR.

Routes
------
GET  /              → redirect to /chat if logged in, else /login
GET  /login         → login page
GET  /auth/start    → begin Epic OAuth2 PKCE flow
GET  /callback      → Epic redirects here with auth code
GET  /chat          → main chat UI
POST /chat/message  → send a message, stream Claude's response (SSE)
GET  /shortcuts     → list shortcuts
POST /shortcuts     → create custom shortcut
DELETE /shortcuts/{key} → delete shortcut
GET  /report        → generate full health summary
GET  /logout        → clear session
"""

import json
import os
import uuid
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

import auth_web
import fhir_client as fhir
from shortcuts import ShortcutStore, BUILTIN_SHORTCUTS

load_dotenv()

ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
SESSION_SECRET     = os.environ.get("SESSION_SECRET", os.urandom(32).hex())
FHIR_BASE_URL      = os.environ["FHIR_BASE_URL"]
EPIC_CLIENT_ID     = os.environ["EPIC_CLIENT_ID"]

app = FastAPI(title="MyMyChart")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, max_age=3600 * 8)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

claude = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_fhir_client(request: Request) -> fhir.FHIRClient:
    token = request.session.get("access_token")
    patient_id = request.session.get("patient_id")
    if not token or not patient_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return fhir.FHIRClient(access_token=token, patient_id=patient_id,
                           fhir_base_url=FHIR_BASE_URL)


def is_logged_in(request: Request) -> bool:
    return bool(request.session.get("access_token"))


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=RedirectResponse)
async def root(request: Request):
    return RedirectResponse("/chat" if is_logged_in(request) else "/login")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})


@app.get("/auth/start", response_class=RedirectResponse)
async def auth_start(request: Request):
    auth_url, state, verifier = auth_web.build_auth_url(FHIR_BASE_URL, EPIC_CLIENT_ID)
    request.session["oauth_state"]    = state
    request.session["oauth_verifier"] = verifier
    return RedirectResponse(auth_url)


@app.get("/callback", response_class=RedirectResponse)
async def auth_callback(request: Request, code: str = None, state: str = None,
                        error: str = None):
    if error:
        return RedirectResponse(f"/login?error={error}")

    stored_state = request.session.pop("oauth_state", None)
    verifier     = request.session.pop("oauth_verifier", None)

    if state != stored_state:
        return RedirectResponse("/login?error=state_mismatch")

    token_data = await auth_web.exchange_code(
        FHIR_BASE_URL, EPIC_CLIENT_ID, code, verifier
    )

    request.session["access_token"]  = token_data["access_token"]
    request.session["patient_id"]    = token_data.get("patient", "")
    request.session["refresh_token"] = token_data.get("refresh_token", "")
    request.session["scope"]         = token_data.get("scope", "")
    return RedirectResponse("/chat")


@app.get("/logout", response_class=RedirectResponse)
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login")


# ---------------------------------------------------------------------------
# Chat routes
# ---------------------------------------------------------------------------

@app.get("/chat", response_class=HTMLResponse)
async def chat_page(request: Request):
    if not is_logged_in(request):
        return RedirectResponse("/login")
    store = ShortcutStore()
    return templates.TemplateResponse("chat.html", {
        "request":   request,
        "shortcuts": {**BUILTIN_SHORTCUTS, **store.load()},
    })


@app.post("/chat/message")
async def chat_message(request: Request, message: str = Form(...)):
    """Stream Claude's response as Server-Sent Events."""
    if not is_logged_in(request):
        raise HTTPException(status_code=401)

    client = get_fhir_client(request)
    store  = ShortcutStore()
    custom = store.load()

    # Expand shortcut keywords
    msg_lower = message.strip().lower()
    if msg_lower in {**BUILTIN_SHORTCUTS, **custom}:
        message = {**BUILTIN_SHORTCUTS, **custom}[msg_lower]["prompt"]

    tools = fhir.build_tools()
    messages = [{"role": "user", "content": message}]

    async def event_stream():
        # Agentic loop — let Claude call FHIR tools as needed
        while True:
            response = claude.messages.create(
                model="claude-opus-4-5",
                max_tokens=4096,
                system=fhir.SYSTEM_PROMPT,
                tools=tools,
                messages=messages,
            )

            # Stream text chunks
            for block in response.content:
                if hasattr(block, "text") and block.text:
                    for chunk in block.text.split(" "):
                        yield f"data: {json.dumps({'type': 'text', 'text': chunk + ' '})}\n\n"

            if response.stop_reason == "tool_use":
                tool_results = []
                for block in response.content:
                    if block.type == "tool_use":
                        result = fhir.execute_tool(client, block.name, block.input)
                        tool_results.append({
                            "type":        "tool_result",
                            "tool_use_id": block.id,
                            "content":     result,
                        })
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user",      "content": tool_results})
            else:
                break

        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Shortcuts routes
# ---------------------------------------------------------------------------

@app.get("/shortcuts", response_class=HTMLResponse)
async def shortcuts_page(request: Request):
    if not is_logged_in(request):
        return RedirectResponse("/login")
    store = ShortcutStore()
    return templates.TemplateResponse("shortcuts.html", {
        "request":          request,
        "builtin":          BUILTIN_SHORTCUTS,
        "custom_shortcuts": store.load(),
    })


@app.post("/shortcuts", response_class=RedirectResponse)
async def add_shortcut(request: Request, key: str = Form(...),
                       label: str = Form(...), prompt: str = Form(...)):
    if not is_logged_in(request):
        raise HTTPException(status_code=401)
    store = ShortcutStore()
    custom = store.load()
    custom[key.lower().strip()] = {"label": label, "prompt": prompt}
    store.save(custom)
    return RedirectResponse("/shortcuts", status_code=303)


@app.delete("/shortcuts/{key}")
async def delete_shortcut(key: str, request: Request):
    if not is_logged_in(request):
        raise HTTPException(status_code=401)
    store = ShortcutStore()
    custom = store.load()
    custom.pop(key, None)
    store.save(custom)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Report route
# ---------------------------------------------------------------------------

@app.get("/report", response_class=HTMLResponse)
async def report_page(request: Request):
    if not is_logged_in(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse("report.html", {"request": request})


@app.get("/report/generate")
async def generate_report(request: Request):
    """Stream full health summary as SSE."""
    if not is_logged_in(request):
        raise HTTPException(status_code=401)

    client = get_fhir_client(request)
    tools  = fhir.build_tools()
    prompt = fhir.REPORT_PROMPT
    messages = [{"role": "user", "content": prompt}]

    async def event_stream():
        while True:
            response = claude.messages.create(
                model="claude-opus-4-5",
                max_tokens=8192,
                system=fhir.SYSTEM_PROMPT,
                tools=tools,
                messages=messages,
            )
            for block in response.content:
                if hasattr(block, "text") and block.text:
                    yield f"data: {json.dumps({'type': 'text', 'text': block.text})}\n\n"
            if response.stop_reason == "tool_use":
                tool_results = []
                for block in response.content:
                    if block.type == "tool_use":
                        result = fhir.execute_tool(client, block.name, block.input)
                        tool_results.append({
                            "type":        "tool_result",
                            "tool_use_id": block.id,
                            "content":     result,
                        })
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user",      "content": tool_results})
            else:
                break
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
