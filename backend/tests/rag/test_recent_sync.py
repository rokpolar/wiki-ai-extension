import time
from types import SimpleNamespace

import pytest
from test_generations import Source, allowed, checkpoint, page

from sffwiki_rag.generations import GenerationStore, SourceUnavailable
from sffwiki_rag.wiki_source import RecentChange


class EventSource(Source):
    def __init__(self, clock, *pages):
        super().__init__(*pages)
        self.clock = clock
        self.events = []
        self.inventories = 0
        self.windows = []
        self.fail_events = self.fail_inventory = False

    def inventory(self):
        self.inventories += 1
        if self.fail_inventory:
            raise ValueError("inventory interrupted")
        records, _ = super().inventory()
        return records, self.clock[0]

    def recent_changes(self, start, end):
        self.windows.append((start, end))
        if self.fail_events:
            raise ValueError("event continuation interrupted")
        return [e for e in self.events if start <= e.observed_at <= end]


@pytest.fixture
def hybrid(tmp_path, monkeypatch):
    clock = [int(time.time())]
    monkeypatch.setattr(
        "sffwiki_rag.generations.time", SimpleNamespace(time=lambda: clock[0])
    )
    store = GenerationStore(tmp_path / "store")
    source = EventSource(clock, page(1, 100), page(2, 101, "Second Product"))
    start = store.sync(source, full_interval=240)
    return store, source, clock, start


def test_incremental_uses_overlap_and_avoids_duplicate_page_fetches(hybrid):
    store, source, clock, full = hybrid
    clock[0] += 5
    source.current[1] = page(1, 150, height=66)
    source.events.append(RecentChange(17, clock[0] - 1, 1, 0, False))

    first = store.sync(source, full_interval=240)
    assert first["reconcile_mode"] == "recent_changes" and first["fetched_pages"] == 1
    assert source.fetched[-1] == [1] and source.inventories == 1
    assert first["verified_at"] == full["verified_at"]
    assert allowed(store.pin()) == {("Maker Box A", 150), ("Second Product", 101)}
    clock[0] += 5
    repeat = store.sync(source, full_interval=240)
    assert repeat["generation"] == first["generation"] and repeat["fetched_pages"] == 0
    assert source.windows[-1][0] == first["rc_cursor"] - 30
    assert len(source.fetched) == 2


def test_failed_incremental_keeps_cursor_and_quarantines_pending_page(hybrid):
    store, source, clock, full = hybrid
    clock[0] += 5
    source.current[1] = page(1, 150, height=66)
    source.events.append(RecentChange(19, clock[0] - 1, 1, 0, False))
    source.fail = True
    with pytest.raises(RuntimeError, match="source interrupted"):
        store.sync(source, full_interval=240)
    assert float(checkpoint(store)["rc_cursor"]) == full["rc_cursor"]
    assert allowed(store.pin()) == {("Second Product", 101)}
    source.fail = False
    source.events.clear()
    clock[0] += 5
    repaired = store.sync(source, full_interval=240)
    assert (
        repaired["reconcile_mode"] == "recent_changes"
        and repaired["fetched_pages"] == 1
    )
    assert allowed(store.pin()) == {("Maker Box A", 150), ("Second Product", 101)}


def test_log_forces_full_and_periodic_reconcile_catches_silent_deletion(hybrid):
    store, source, clock, full = hybrid
    clock[0] += 5
    del source.current[1]
    source.events.append(RecentChange(23, clock[0] - 1, None, 6, True))
    fallback = store.sync(source, full_interval=240)
    assert fallback["full_reconcile_reason"] == "change_requires_full"
    assert allowed(store.pin()) == {("Second Product", 101)}
    clock[0] += 5
    delta = store.sync(source, full_interval=240)
    assert delta["reconcile_mode"] == "recent_changes" and source.inventories == 2

    del source.current[2]
    clock[0] += 240
    periodic = store.sync(source, full_interval=240)
    assert periodic["full_reconcile_reason"] == "full_due"
    assert allowed(store.pin()) == set()
    assert periodic["verified_at"] > full["verified_at"]


def test_failed_event_and_inventory_windows_never_extend_visibility(hybrid):
    store, source, clock, full = hybrid
    clock[0] += 5
    source.fail_events = source.fail_inventory = True
    with pytest.raises(ValueError, match="inventory interrupted"):
        store.sync(source, full_interval=240)
    current = checkpoint(store)
    assert (
        float(current["rc_cursor"])
        == float(current["verified_at"])
        == full["verified_at"]
    )
    clock[0] += 300
    with pytest.raises(SourceUnavailable, match="source_stale"):
        store.pin()


def test_event_feed_unavailable_falls_back_to_current_full_inventory(hybrid):
    store, source, clock, _ = hybrid
    source.fail_events = True
    source.current[2] = page(2, 155, "Updated Product")
    clock[0] += 5
    result = store.sync(source, full_interval=240)
    assert result["reconcile_mode"] == "full"
    assert result["full_reconcile_reason"] == "recent_changes_unavailable"
    assert result["verified_at"] == clock[0] and source.inventories == 2
    assert ("Updated Product", 155) in allowed(store.pin())
