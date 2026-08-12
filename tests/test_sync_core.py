from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import pytest

from coalescer.sync import Coalescer
from tests.helpers import SyncCalls


def test_concurrent_calls_from_threads_collapse_into_one() -> None:
    group = Coalescer()
    calls = SyncCalls()
    start = threading.Barrier(20)

    def call() -> dict[str, int]:
        start.wait()
        return group.do("article:1", calls.load, 1)

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(call) for _ in range(20)]
        results = [future.result(timeout=1) for future in futures]

    assert calls.count == 1
    assert all(result is results[0] for result in results)


def test_different_keys_do_not_collapse() -> None:
    group = Coalescer()
    calls = SyncCalls()
    start = threading.Barrier(20)

    def call(article_id: int) -> dict[str, int]:
        start.wait()
        return group.do(f"article:{article_id}", calls.load, article_id)

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(call, i % 5) for i in range(20)]
        results = [future.result(timeout=1) for future in futures]

    assert calls.count == 5
    assert {result["id"] for result in results} == {0, 1, 2, 3, 4}


def test_sequential_calls_are_not_cached() -> None:
    group = Coalescer()
    calls = SyncCalls()

    group.do("article:1", calls.load, 1, delay=0)
    group.do("article:1", calls.load, 1, delay=0)

    assert calls.count == 2
    assert len(group) == 0


def test_keyword_arguments_reach_the_function() -> None:
    group = Coalescer()

    def work(*, key: str, fn: str) -> tuple[str, str]:
        return key, fn

    assert group.do("flight", work, key="argument", fn="argument too") == ("argument", "argument too")


def test_exception_is_shared_by_every_waiter_and_not_remembered() -> None:
    group = Coalescer()
    calls = 0
    lock = threading.Lock()

    def boom() -> None:
        nonlocal calls
        with lock:
            calls += 1
        time.sleep(0.02)
        raise RuntimeError("db is down")

    start = threading.Barrier(10)

    def fail() -> None:
        start.wait()
        group.do("k", boom)

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(fail) for _ in range(10)]
        errors = [future.exception(timeout=1) for future in futures]

    assert calls == 1
    assert isinstance(errors[0], RuntimeError)
    assert all(error is errors[0] for error in errors)

    with pytest.raises(RuntimeError, match="db is down"):
        group.do("k", boom)
    assert calls == 2
    assert len(group) == 0


def test_forget_starts_a_new_flight_and_keeps_the_current_one() -> None:
    group = Coalescer()
    started = threading.Event()
    release = threading.Event()
    calls = 0
    lock = threading.Lock()

    def slow() -> str:
        nonlocal calls
        with lock:
            calls += 1
        started.set()
        assert release.wait(timeout=1)
        return "old"

    def replacement() -> str:
        nonlocal calls
        with lock:
            calls += 1
        return "new"

    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(group.do, "k", slow)
        assert started.wait(timeout=1)
        assert group.forget("k") is True

        assert group.do("k", replacement) == "new"
        assert len(group) == 0

        release.set()
        assert old.result(timeout=1) == "old"

    assert calls == 2
    assert len(group) == 0


def test_settling_forgotten_flight_does_not_remove_its_replacement() -> None:
    group = Coalescer()
    old_started = threading.Event()
    old_release = threading.Event()
    replacement_started = threading.Event()
    replacement_release = threading.Event()
    calls: list[str] = []
    lock = threading.Lock()

    class ReleaseReplacementWhenFollowerLooksUp:
        def __init__(self) -> None:
            self.follower: threading.Thread | None = None

        def __hash__(self) -> int:
            if threading.current_thread() is self.follower:
                replacement_release.set()
            return hash("k")

    key = ReleaseReplacementWhenFollowerLooksUp()

    def work(name: str, started: threading.Event, release: threading.Event) -> str:
        with lock:
            calls.append(name)
        started.set()
        assert release.wait(timeout=1)
        return name

    def follow() -> str:
        key.follower = threading.current_thread()
        return group.do(key, lambda: "unexpected third flight")

    with ThreadPoolExecutor(max_workers=3) as pool:
        old = pool.submit(group.do, key, work, "old", old_started, old_release)
        assert old_started.wait(timeout=1)
        assert group.forget(key) is True

        replacement = pool.submit(group.do, key, work, "new", replacement_started, replacement_release)
        assert replacement_started.wait(timeout=1)

        old_release.set()
        assert old.result(timeout=1) == "old"
        assert len(group) == 1

        follower = pool.submit(follow)

        assert replacement.result(timeout=1) == "new"
        assert follower.result(timeout=1) == "new"

    assert calls == ["old", "new"]
    assert len(group) == 0


def test_forget_reports_when_there_was_nothing_to_forget() -> None:
    group = Coalescer()

    assert group.forget("nobody") is False


def test_unhashable_key_is_rejected_with_a_useful_message() -> None:
    group = Coalescer()

    with pytest.raises(TypeError, match="hashable"):
        group.do({"article": 1}, lambda: None)  # type: ignore[arg-type]


def test_a_flight_that_joins_itself_is_refused_and_the_group_recovers() -> None:
    group = Coalescer()

    def work() -> None:
        group.do("k", work)

    with pytest.raises(RuntimeError, match="cannot join itself"):
        group.do("k", work)

    assert len(group) == 0
    assert group.do("k", lambda: "done") == "done"


def test_the_self_join_message_does_not_render_the_whole_key() -> None:
    group = Coalescer()
    key = tuple(range(100))

    def work() -> None:
        group.do(key, work)

    with pytest.raises(RuntimeError) as caught:
        group.do(key, work)

    assert "99" not in str(caught.value)


def test_a_flight_can_start_another_one() -> None:
    group = Coalescer()

    def outer() -> str:
        return group.do("inner", lambda: "done")

    assert group.do("outer", outer) == "done"
    assert len(group) == 0


def wait_for(condition: Callable[[], bool], *, what: str) -> None:
    deadline = time.monotonic() + 1
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.001)


def test_a_leader_whose_cleanup_fails_still_delivers_to_its_followers() -> None:
    group = Coalescer()
    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    lookups: set[int] = set()
    outcomes: dict[str, object] = {}

    class KeyThatStopsHashing:
        broken = False

        def __hash__(self) -> int:
            if KeyThatStopsHashing.broken:
                raise RuntimeError("the key stopped hashing")
            with lock:
                lookups.add(threading.get_ident())
            return hash("k")

        def __eq__(self, other: object) -> bool:
            return self is other

    key = KeyThatStopsHashing()

    def work() -> str:
        started.set()
        assert release.wait(timeout=1)
        return "loaded"

    def call(name: str) -> None:
        try:
            outcomes[name] = group.do(key, work)
        except BaseException as exc:
            outcomes[name] = exc

    # Daemon threads: on a regression the follower waits forever, and a pool would join it on the
    # way out and hang the run instead of failing here.
    threading.Thread(target=call, args=("leader",), daemon=True).start()
    assert started.wait(timeout=1)
    threading.Thread(target=call, args=("follower",), daemon=True).start()
    wait_for(lambda: len(lookups) == 2, what="the follower to join the flight")

    KeyThatStopsHashing.broken = True
    release.set()
    wait_for(lambda: len(outcomes) == 2, what="both callers to come back")

    assert outcomes["follower"] == "loaded"
    assert isinstance(outcomes["leader"], RuntimeError)
    assert "stopped hashing" in str(outcomes["leader"])

    # The stale entry is harmless because its future is settled: the next caller replaces it.
    KeyThatStopsHashing.broken = False
    assert len(group) == 1
    assert group.do(key, lambda: "again") == "again"
    assert len(group) == 0


def test_a_leader_that_leaves_without_settling_does_not_strand_its_followers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Coalescer()
    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    lookups: set[int] = set()
    outcomes: dict[str, BaseException] = {}

    class Key:
        def __hash__(self) -> int:
            with lock:
                lookups.add(threading.get_ident())
            return hash("k")

        def __eq__(self, other: object) -> bool:
            return self is other

    def interrupt(self: Future[object], result: object) -> None:
        raise KeyboardInterrupt

    # No caller code sits between the work returning and the result being published, so taking
    # set_result away is the only way into that window.
    monkeypatch.setattr(Future, "set_result", interrupt)

    key = Key()

    def work() -> str:
        started.set()
        assert release.wait(timeout=1)
        return "loaded"

    def call(name: str) -> None:
        try:
            group.do(key, work)
        except BaseException as exc:
            outcomes[name] = exc

    threading.Thread(target=call, args=("leader",), daemon=True).start()
    assert started.wait(timeout=1)
    threading.Thread(target=call, args=("follower",), daemon=True).start()
    wait_for(lambda: len(lookups) == 2, what="the follower to join the flight")

    release.set()
    wait_for(lambda: len(outcomes) == 2, what="the follower to stop waiting for a result nobody set")

    assert isinstance(outcomes["leader"], KeyboardInterrupt)
    assert isinstance(outcomes["follower"], RuntimeError)
    assert "abandoned" in str(outcomes["follower"])
    assert len(group) == 0


def test_interrupting_flight_publication_does_not_leave_an_unsettled_flight() -> None:
    group = Coalescer()

    class InterruptAfterPublishing(dict[Hashable, Any]):
        published: Future[Any] | None = None
        interrupt = True

        def __setitem__(self, key: Hashable, flight: Any) -> None:
            super().__setitem__(key, flight)
            self.published = flight.future
            if self.interrupt:
                self.interrupt = False
                raise KeyboardInterrupt

    registry = InterruptAfterPublishing()
    group._registry = registry

    with pytest.raises(KeyboardInterrupt):
        group.do("k", lambda: "unreachable")

    assert registry.published is not None
    with pytest.raises(RuntimeError, match="abandoned"):
        registry.published.result(timeout=0)
    assert len(group) == 0
    assert group.do("k", lambda: "fresh") == "fresh"


def test_abandoning_a_flight_does_not_render_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    group = Coalescer()
    rendered = False

    class Key:
        def __hash__(self) -> int:
            return hash("k")

        def __repr__(self) -> str:
            nonlocal rendered
            rendered = True
            raise RuntimeError("the key cannot be rendered")

    def interrupt(self: Future[object], result: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(Future, "set_result", interrupt)

    with pytest.raises(KeyboardInterrupt):
        group.do(Key(), lambda: "loaded")

    assert rendered is False
    assert len(group) == 0


def test_repr_reports_flights_in_progress() -> None:
    group = Coalescer()
    started = threading.Event()
    release = threading.Event()

    def work() -> None:
        started.set()
        assert release.wait(timeout=1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(group.do, "k", work)
        assert started.wait(timeout=1)
        assert repr(group) == "<Coalescer in_flight=1>"
        release.set()
        future.result(timeout=1)

    assert repr(group) == "<Coalescer in_flight=0>"
