"""Keep unit tests offline; runtime metrics and queue workers have dedicated tests."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def isolate_runtime_side_effects(monkeypatch):
    import full_reports
    import agents.report_pipeline as pipeline
    monkeypatch.setenv("REPORT_JOB_WORKER", "0")
    monkeypatch.setenv("FULL_REPORTS_ENABLED", "1")
    monkeypatch.setattr(full_reports, "record_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "checkpoint", lambda stage, identity, compute: compute())
    # CVM archives are read in a background thread; tests that need them stub the read itself.
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, "rows_for", lambda symbol, kind='quarterly': [])
    # Splits come from the quote provider; tests that need one stub it themselves.
    import portfolio
    monkeypatch.setattr(portfolio, "splits", lambda symbol: [])
