from types import SimpleNamespace

import pytest

from services.event_retry_policy import (
    DEAD_LETTER_QUEUE,
    MAIN_QUEUE,
    MAX_RETRIES,
    RETRY_DELAY_MS,
    RETRY_QUEUE,
    get_retry_count,
    next_retry_count,
    should_retry,
)


def test_default_retry_count_is_zero():
    assert get_retry_count(None) == 0


def test_retry_count_is_read_from_headers():
    properties = SimpleNamespace(headers={"x-retry-count": 2})
    assert get_retry_count(properties) == 2


def test_invalid_retry_count_is_rejected():
    properties = SimpleNamespace(headers={"x-retry-count": "invalid"})
    with pytest.raises(ValueError, match="Invalid x-retry-count header"):
        get_retry_count(properties)


def test_negative_retry_count_is_rejected():
    properties = SimpleNamespace(headers={"x-retry-count": -1})
    with pytest.raises(ValueError, match="Invalid x-retry-count header"):
        get_retry_count(properties)


def test_boolean_retry_count_is_rejected():
    properties = SimpleNamespace(headers={"x-retry-count": True})
    with pytest.raises(ValueError, match="Invalid x-retry-count header"):
        get_retry_count(properties)


def test_retry_count_increments():
    assert next_retry_count(0) == 1
    assert next_retry_count(1) == 2
    assert next_retry_count(2) == 3


def test_retry_limit_is_three():
    assert MAX_RETRIES == 3
    assert should_retry(0)
    assert should_retry(1)
    assert should_retry(2)
    assert not should_retry(3)


def test_retry_limit_prevents_an_extra_retry():
    with pytest.raises(ValueError):
        next_retry_count(3)


def test_queue_settings():
    assert MAIN_QUEUE == "claim_events"
    assert RETRY_QUEUE == "claim_events_retry"
    assert DEAD_LETTER_QUEUE == "claim_events_dead"
    assert RETRY_DELAY_MS == 30_000


def test_default_in_progress_retry_count_is_zero():
    from services.event_retry_policy import get_in_progress_retry_count

    assert get_in_progress_retry_count(None) == 0


def test_in_progress_retry_count_is_read_from_headers():
    from services.event_retry_policy import get_in_progress_retry_count

    properties = SimpleNamespace(headers={"x-in-progress-count": 4})
    assert get_in_progress_retry_count(properties) == 4


def test_invalid_in_progress_retry_count_is_rejected():
    from services.event_retry_policy import get_in_progress_retry_count

    properties = SimpleNamespace(headers={"x-in-progress-count": "invalid"})
    with pytest.raises(ValueError, match="Invalid x-in-progress-count header"):
        get_in_progress_retry_count(properties)


def test_negative_in_progress_retry_count_is_rejected():
    from services.event_retry_policy import get_in_progress_retry_count

    properties = SimpleNamespace(headers={"x-in-progress-count": -1})
    with pytest.raises(ValueError, match="Invalid x-in-progress-count header"):
        get_in_progress_retry_count(properties)


def test_boolean_in_progress_retry_count_is_rejected():
    from services.event_retry_policy import get_in_progress_retry_count

    properties = SimpleNamespace(headers={"x-in-progress-count": True})
    with pytest.raises(ValueError, match="Invalid x-in-progress-count header"):
        get_in_progress_retry_count(properties)


def test_in_progress_retry_limit_is_thirty():
    from services.event_retry_policy import (
        MAX_IN_PROGRESS_RETRIES,
        should_retry_in_progress,
    )

    assert MAX_IN_PROGRESS_RETRIES == 30
    assert should_retry_in_progress(0)
    assert should_retry_in_progress(29)
    assert not should_retry_in_progress(30)


def test_in_progress_retry_count_increments():
    from services.event_retry_policy import next_in_progress_retry_count

    assert next_in_progress_retry_count(0) == 1
    assert next_in_progress_retry_count(1) == 2
    assert next_in_progress_retry_count(29) == 30


def test_in_progress_retry_limit_prevents_an_extra_retry():
    from services.event_retry_policy import next_in_progress_retry_count

    with pytest.raises(ValueError):
        next_in_progress_retry_count(30)
