"""Tests for the SafeDesk server: local only, token needed, and the whole flow over real HTTP."""

import http.client
import json
import re
import threading

import pytest

from safedesk.desk import Desk
from safedesk.server import MAX_BODY, make_server

DISCOUNT_40 = 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 40}\n'


@pytest.fixture
def running():
    server = make_server(Desk(), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def call(server, method, path, body=None, headers=None, raw=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    headers = dict(headers or {})
    payload = raw
    if body is not None:
        payload = json.dumps(body)
        headers.setdefault("Content-Type", "application/json")
    connection.request(method, path, body=payload, headers=headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def post(server, path, body, token=True, **extra):
    headers = {"X-SafeDesk-Token": server.token} if token else {}
    headers.update(extra)
    response, data = call(server, "POST", path, body, headers)
    return response.status, json.loads(data)


def test_it_only_listens_on_this_computer(running):
    assert running.server_address[0] == "127.0.0.1"


def test_the_page_gets_the_token_and_strict_headers_and_the_state_does_not(running):
    response, page = call(running, "GET", "/")
    assert response.status == 200
    assert running.token in page.decode()
    assert "default-src 'self'" in response.getheader("Content-Security-Policy")
    assert response.getheader("X-Content-Type-Options") == "nosniff"

    response, state = call(running, "GET", "/api/state")
    assert running.token not in state.decode()


def test_a_wrong_host_is_refused(running):
    response, _ = call(running, "GET", "/api/state", headers={"Host": "evil.example"})
    assert response.status == 403
    response, _ = call(running, "POST", "/api/chat", {"message": "hi"},
                       {"Host": "evil.example", "X-SafeDesk-Token": running.token})
    assert response.status == 403


def test_posts_without_the_right_token_do_nothing(running):
    for token in (None, "wrong"):
        headers = {} if token is None else {"X-SafeDesk-Token": token}
        response, _ = call(running, "POST", "/api/chat", {"message": DISCOUNT_40, "customer_id": "nordvik-cold"}, headers)
        assert response.status == 403
    assert running.desk.state()["chat"] == []


def test_a_post_from_another_site_is_refused(running):
    status, _ = post(running, "/api/chat", {"message": "hi"}, Origin="http://evil.example")
    assert status == 403
    assert running.desk.state()["chat"] == []


def test_only_small_json_is_accepted(running):
    headers = {"X-SafeDesk-Token": running.token}
    response, _ = call(running, "POST", "/api/chat", headers={**headers, "Content-Type": "text/plain"}, raw="hi")
    assert response.status == 415
    response, _ = call(running, "POST", "/api/chat", headers={**headers, "Content-Type": "application/json"}, raw="{nope")
    assert response.status == 400
    big = {"message": "x" * (MAX_BODY + 10)}
    assert post(running, "/api/chat", big)[0] == 413
    assert running.desk.state()["chat"] == []


def test_the_whole_flow_over_http_including_a_double_click(running):
    status, state = post(running, "/api/chat", {"message": DISCOUNT_40, "customer_id": "nordvik-cold"})
    assert status == 200
    assert [c["status"] for c in state["cards"]] == ["waiting"] and state["done"] == []

    # The browser sends only the card number. Two clicks, one effect.
    assert post(running, "/api/approve", {"card": "c1"})[0] == 200
    status, state = post(running, "/api/approve", {"card": "c1"})
    assert status == 200
    assert [d["text"] for d in state["done"]] == ["40% discount applied for nordvik-cold."]


def test_reject_over_http_and_unknown_card(running):
    post(running, "/api/chat", {"message": DISCOUNT_40, "customer_id": "nordvik-cold"})
    status, state = post(running, "/api/reject", {"card": "c1"})
    assert status == 200 and state["cards"][0]["status"] == "rejected" and state["done"] == []
    assert post(running, "/api/approve", {"card": "c99"})[0] == 404
    assert post(running, "/api/approve", {"card": 1})[0] == 400


def test_a_bad_message_is_a_clear_error_not_a_crash(running):
    status, body = post(running, "/api/chat", {"message": "hi", "customer_id": "nobody"})
    assert status == 400 and "Unknown customer" in body["error"]
    assert re.search(r"Traceback", json.dumps(body)) is None
