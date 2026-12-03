import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import runtime  # noqa: E402


def test_run_store_is_capped_and_lists_newest_first(monkeypatch) -> None:
    monkeypatch.setattr(runtime, "MAX_RUNS", 5)
    monkeypatch.setattr(runtime, "RUNS", runtime.OrderedDict())
    ids = [runtime.start_run("t", {"i": i})["id"] for i in range(8)]
    assert len(runtime.RUNS) == 5
    assert [r["id"] for r in runtime.list_runs(3)] == ids[::-1][:3]
    assert runtime.finish_run(ids[0], "completed", "late") == {}  # evicted run: no KeyError
