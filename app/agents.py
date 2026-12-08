"""ADK multi-agent swarm: four specialists run in sequence, sharing results via session state.

Instruction placeholders use ADK's optional form `{key?}`: a plain `{key}` raises KeyError when the upstream
agent produced no text (e.g. it only made tool calls), which would abort the whole run."""
import contextvars
import os
import time

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

from . import tools
from .trace import Trace

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
APP = "relief_swarm"


MAX_EVENTS, MAX_EVENT_CHARS = 30, 600  # bound what a model can push to clients

# Per-request context set by the API layer: {"trace": Trace, "urgency": int}. A ContextVar keeps concurrent
# requests apart and lets tests replace run_swarm without changing its (item, quantity, destination) signature.
run_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("run_ctx", default=None)

# Low temperature and a token cap keep the free Gemini tier going and make tool use predictable.
GEN_CONFIG = types.GenerateContentConfig(temperature=0.1, max_output_tokens=512)


def _agent(name: str, instruction: str, fns: list, key: str) -> LlmAgent:
    return LlmAgent(name=name, model=MODEL, instruction=instruction, tools=fns, output_key=key,
                    generate_content_config=GEN_CONFIG)


def build_swarm() -> SequentialAgent:
    monitor = _agent(
        "hazard_monitor",
        "You are the Hazard Monitor. Call get_hazard_report once. Summarize in 2 sentences which locations "
        "have high or severe risk and which roads are closed.",
        [tools.get_hazard_report], "hazards",
    )
    supplier = _agent(
        "supplier_agent",
        "You are the Supplier Agent. The user message holds a relief request (item, quantity, destination code). "
        "Call find_supply with exactly those values. Report the allocations (supplier_id, quantity, mode) and any "
        "shortfall. Mode hybrid or drone means a drone carries at most 5 kg, so quantities are capped. "
        "Hazards: {hazards?}",
        [tools.find_supply], "supply_plan",
    )
    router = _agent(
        "route_agent",
        "You are the Route Agent. For each supplier allocation in {supply_plan?}, call plan_route from the supplier node "
        "to the destination. If the destination is cut off by road, plan_route returns a hybrid truck plus drone plan; "
        "you may call plan_drone_leg to check a straight drone flight (range, 20 percent battery reserve, wind ceiling "
        "45 km/h). Flag any allocation with no safe route and say which risky locations each route passes.",
        [tools.plan_route, tools.plan_drone_leg], "route_plan",
    )
    dispatcher = _agent(
        "dispatch_agent",
        "You are the Dispatch Agent. For each allocation in {supply_plan?} that has a safe route in {route_plan?}, call "
        "dispatch_delivery(supplier_id, item, quantity, destination, urgency) using the urgency from the user message. "
        "If an order reports remaining > 0, call it again for the remainder. Finish with one sentence per order created.",
        [tools.dispatch_delivery], "dispatch_report",
    )
    return SequentialAgent(name="relief_swarm", sub_agents=[monitor, supplier, router, dispatcher])


def _usage(ev) -> tuple[int, int]:
    u = getattr(ev, "usage_metadata", None)
    return (getattr(u, "prompt_token_count", 0) or 0, getattr(u, "candidates_token_count", 0) or 0) if u else (0, 0)


async def run_swarm(item: str, quantity: int, destination: str) -> list[dict]:
    """Run the swarm and return a readable event log. Raises on any model/credential failure.
    Per-tool latency and token usage go to the Trace in run_ctx when the API layer supplied one."""
    ctx = run_ctx.get() or {}
    trace: Trace | None = ctx.get("trace")
    urgency = ctx.get("urgency", 3)
    runner = InMemoryRunner(agent=build_swarm(), app_name=APP)
    session = await runner.session_service.create_session(app_name=APP, user_id="operator")
    msg = types.Content(role="user", parts=[types.Part(text=(
        f"Relief request: item={item}, quantity={quantity}, destination={destination}, urgency={urgency}"))])
    events: list[dict] = []
    started: dict[tuple[str, str], tuple[float, int, int]] = {}
    last = time.perf_counter()
    async for ev in runner.run_async(user_id="operator", session_id=session.id, new_message=msg):
        tin, tout = _usage(ev)
        for p in (ev.content.parts if ev.content and ev.content.parts else []):
            if p.function_call:
                events.append({"agent": ev.author, "message": f"called {p.function_call.name}"})
                started[(ev.author, p.function_call.name or "")] = (time.perf_counter(), tin, tout)
                tin = tout = 0
            elif p.function_response and trace:
                fname = p.function_response.name or ""
                t0, ti, to = started.pop((ev.author, fname), (0.0, 0, 0))
                if t0:
                    trace.add(ev.author, fname, (time.perf_counter() - t0) * 1000, "ok", "gemini", ti, to)
            elif p.text and ev.is_final_response():
                events.append({"agent": ev.author, "message": p.text.strip()[:MAX_EVENT_CHARS]})
                if trace:
                    trace.add(ev.author, "summarize", (time.perf_counter() - last) * 1000, "ok", "gemini", tin, tout)
        last = time.perf_counter()
    return events[:MAX_EVENTS]


async def translate(text: str, lang: str) -> str:
    """Translate a short driver brief with Gemini. Raises on any failure; the caller falls back to English."""
    from google import genai
    names = {"ml": "Malayalam", "hi": "Hindi"}
    client = genai.Client()
    resp = await client.aio.models.generate_content(
        model=MODEL, config=GEN_CONFIG,
        contents=f"Translate into {names[lang]}. Keep codes, numbers and place names. Output only the translation. {text}")
    out = (resp.text or "").strip()
    if not out:
        raise RuntimeError("empty translation")
    return out[:400]


async def rewrite_sitrep(text_prompt: str) -> str:
    """One bounded Gemini call (same client, model and token cap as the swarm). Raises on any failure."""
    from google import genai
    resp = await genai.Client().aio.models.generate_content(model=MODEL, config=GEN_CONFIG, contents=text_prompt)
    out = (resp.text or "").strip()
    if not out:
        raise RuntimeError("empty reply")
    return out
