from __future__ import annotations

import httpx
import uuid


def test_session_bootstrap_is_automatic_and_cookie_is_httponly(live_http_server):
    with httpx.Client(base_url=live_http_server) as client:
        response = client.get("/api/session")
        assert response.status_code == 200
        assert response.json()["session_ready"] is True
        assert response.json()["login_required"] is False
        cookie = response.cookies.get("docuflow_session")
        assert cookie
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        assert cookie


def test_write_endpoints_require_session_and_csrf(live_http_server):
    payload = {"documents": [{}, {}]}
    with httpx.Client(base_url=live_http_server) as anonymous:
        no_session = anonymous.post("/api/documents/compare", json=payload)
        assert no_session.status_code == 401

    with httpx.Client(base_url=live_http_server) as client:
        boot = client.get("/api/session")
        assert boot.status_code == 200
        missing_csrf = client.post("/api/documents/compare", json=payload)
        assert missing_csrf.status_code == 403
        bad_origin = client.post(
            "/api/documents/compare",
            json=payload,
            headers={"X-DocuFlow-CSRF": boot.json()["csrf_token"], "Origin": "https://attacker.invalid"},
        )
        assert bad_origin.status_code == 403


def test_ending_session_revokes_old_cookie_and_new_session_is_created(live_http_server):
    with httpx.Client(base_url=live_http_server) as client:
        boot = client.get("/api/session")
        old_cookie = client.cookies.get("docuflow_session")
        end = client.post(
            "/api/session/end",
            headers={"X-DocuFlow-CSRF": boot.json()["csrf_token"]},
        )
        assert end.status_code == 200
        assert end.json()["session_ended"] is True
        # A client presenting the revoked cookie must receive a fresh session.
        with httpx.Client(base_url=live_http_server, cookies={"docuflow_session": old_cookie}) as stale_client:
            new_boot = stale_client.get("/api/session")
            assert new_boot.status_code == 200
            assert new_boot.json()["session_ready"] is True
            assert new_boot.cookies.get("docuflow_session") != old_cookie



def test_expired_session_and_progress_rows_are_pruned_from_sqlite(monkeypatch, tmp_path):
    import time
    from backend.sessions import store

    monkeypatch.setenv("DOCUFLOW_DATABASE_PATH", str(tmp_path / "sessions.sqlite3"))
    store.initialize_database()
    raw_token, session, _created = store.get_or_create_browser_session(None)
    job_id = "expired-" + uuid.uuid4().hex
    store.create_inspection_job(job_id, session.session_hash, job_ttl_seconds=60)

    summary = store.cleanup_expired_session_data(
        now=time.time() + store.settings.session_ttl_seconds + 70
    )
    assert summary["expired_jobs_removed"] == 1
    assert summary["expired_sessions_removed"] == 1
    assert store.get_browser_session(raw_token) is None
