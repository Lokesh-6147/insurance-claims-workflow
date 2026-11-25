from uuid import UUID

from app import app as flask_app


flask_app.config["TESTING"] = True


def test_response_includes_valid_correlation_id():
    with flask_app.test_client() as client:
        response = client.get("/")

    correlation_id = response.headers.get("X-Correlation-ID")

    assert response.status_code == 200
    assert correlation_id is not None

    # Confirm the value is a valid UUID.
    UUID(correlation_id)


def test_each_request_gets_a_unique_correlation_id():
    with flask_app.test_client() as client:
        first_response = client.get("/")
        second_response = client.get("/")

    first_id = first_response.headers.get("X-Correlation-ID")
    second_id = second_response.headers.get("X-Correlation-ID")

    assert first_id is not None
    assert second_id is not None
    assert first_id != second_id
