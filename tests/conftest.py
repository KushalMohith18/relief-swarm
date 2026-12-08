import pytest

from app import main, tools

REAL_REFRESH = tools.refresh_weather  # unpatched, for tests of the real cache/fallback logic


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    tools.STATE.reset()
    # offline, deterministic weather: no network in tests
    monkeypatch.setattr(tools, "refresh_weather", lambda force=False: tools.STATE.weather.update(
        {n: {"precip_mm": 0.0, "wind_kmh": 0.0, "wind_dir": 0.0, "risk": "low"} for n in tools.NODES}) or "test")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    main.limiter.clear()
    main._llm_calls.clear()
    tools.refresh_weather()
