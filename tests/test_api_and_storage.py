"""Tests for deduplication, SQLite offline queue, and Web API prize claim sync."""

from __future__ import annotations

import json

import httpx

from piscan.actions.api_client import ApiSyncWorker, PrizeApiClient
from piscan.config import ApiConfig
from piscan.qr.dedup import ScanDeduplicator
from piscan.storage.sqlite_store import SQLiteStore


def test_deduplicator_cooldown() -> None:
    dedup = ScanDeduplicator(cooldown_seconds=2.5)
    assert dedup.should_accept("WIN-1", now=10.0) is True
    assert dedup.should_accept("WIN-1", now=11.0) is False
    assert dedup.should_accept("WIN-2", now=11.2) is True
    assert dedup.should_accept("WIN-1", now=12.6) is True


def test_api_client_success_duplicate_and_offline_retry(tmp_path) -> None:
    db_path = tmp_path / "scans.db"
    store = SQLiteStore(db_path)

    state = {"online": True, "claimed": set()}

    def handler(request: httpx.Request) -> httpx.Response:
        if not state["online"]:
            raise httpx.ConnectError("Network offline", request=request)
        payload = json.loads(request.content.decode("utf-8"))
        code = payload["qr_code"]
        if code in state["claimed"]:
            return httpx.Response(
                409,
                json={
                    "success": False,
                    "status": "already_claimed",
                    "winner_name": "คุณเอ",
                    "prize_name": "ทองคำ",
                    "message": "รับรางวัลไปแล้ว",
                },
            )
        state["claimed"].add(code)
        return httpx.Response(
            200,
            json={
                "success": True,
                "status": "claimed",
                "winner_name": "คุณเอ",
                "prize_name": "ทองคำ",
                "message": "บันทึกสำเร็จ",
            },
        )

    cfg = ApiConfig(enabled=True, url="https://api.test/claim")
    client = PrizeApiClient(cfg, transport=httpx.MockTransport(handler))

    # 1. First claim succeeds
    rec1 = store.insert_scan("WIN-A", "reticle")
    res1 = client.submit_claim(rec1)
    assert res1.sync_status == "claimed"
    assert res1.winner_name == "คุณเอ"
    assert res1.prize_name == "ทองคำ"
    store.update_sync_result(rec1.id, res1.sync_status, res1.http_status, res1.winner_name, res1.prize_name, res1.api_message)

    # 2. Same code returns already_claimed (409)
    rec2 = store.insert_scan("WIN-A", "reticle")
    res2 = client.submit_claim(rec2)
    assert res2.sync_status == "already_claimed"
    assert res2.should_retry is False
    store.update_sync_result(rec2.id, res2.sync_status, res2.http_status, res2.winner_name, res2.prize_name, res2.api_message)

    # 3. Network offline -> stays pending in SQLite, then syncs when online
    state["online"] = False
    rec3 = store.insert_scan("WIN-B", "hailo:cell phone")
    res3 = client.submit_claim(rec3)
    assert res3.sync_status == "pending"
    assert res3.should_retry is True
    store.update_sync_result(rec3.id, res3.sync_status, api_message=res3.api_message, increment_retry=True)
    assert store.count_pending() == 1

    state["online"] = True
    worker = ApiSyncWorker(store, client, cfg)
    synced = worker.sync_pending_once()
    assert synced == 1
    assert store.count_pending() == 0
    updated = store.get_by_id(rec3.id)
    assert updated is not None
    assert updated.sync_status == "claimed"

    client.close()
    store.close()


def test_api_error_branches_and_manual_retry_past_max(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "errors.db")
    mode = {"case": "500"}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["case"] == "500":
            return httpx.Response(500, json={"message": "Server busy"})
        if mode["case"] == "400":
            return httpx.Response(400, json={"success": False, "message": "Invalid code"})
        if mode["case"] == "200_false":
            return httpx.Response(200, json={"success": False, "message": "Not eligible"})
        if mode["case"] == "200_str_false":
            return httpx.Response(200, json={"success": "false", "message": "Rejected string"})
        return httpx.Response(200, json={"success": True, "winner_name": "Recovered", "prize_name": "Gift"})

    cfg = ApiConfig(enabled=True, url="https://api.test/claim", max_retries=2)
    client = PrizeApiClient(cfg, transport=httpx.MockTransport(handler))
    worker = ApiSyncWorker(store, client, cfg)

    # 500 -> stays pending and increments retry_count until max_retries=2
    r500 = store.insert_scan("WIN-500", "reticle")
    assert worker.sync_pending_once() == 0
    assert worker.sync_pending_once() == 0
    assert store.get_by_id(r500.id).retry_count == 2  # type: ignore[union-attr]

    # Server recovers, auto-sync skips exhausted record, manual force_all recovers it
    mode["case"] = "ok"
    assert worker.sync_pending_once(ignore_retry_limit=False) == 0
    assert worker.sync_pending_once(ignore_retry_limit=True) == 1
    assert store.get_by_id(r500.id).sync_status == "claimed"  # type: ignore[union-attr]

    # 400 -> invalid, no retry
    mode["case"] = "400"
    r400 = store.insert_scan("BAD-400", "reticle")
    res400 = client.submit_claim(r400)
    assert res400.sync_status == "invalid"
    assert res400.should_retry is False

    # 200 with success=false -> invalid, no retry
    mode["case"] = "200_false"
    r200f = store.insert_scan("NO-ELIG", "reticle")
    res200f = client.submit_claim(r200f)
    assert res200f.sync_status == "invalid"
    assert res200f.api_message == "Not eligible"

    # 200 with string success="false" -> invalid, no retry
    mode["case"] = "200_str_false"
    r200sf = store.insert_scan("STR-FALSE", "reticle")
    res200sf = client.submit_claim(r200sf)
    assert res200sf.sync_status == "invalid"
    assert res200sf.api_message == "Rejected string"

    client.close()
    store.close()


def test_api_client_form_body_format(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "form.db")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["content_type"] = request.headers.get("content-type", "")
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"success": True, "winner_name": "Form OK"})

    cfg = ApiConfig(enabled=True, url="https://api.test/form", body_format="form", payload_field="ticket_id")
    client = PrizeApiClient(cfg, transport=httpx.MockTransport(handler))
    rec = store.insert_scan("T-999", "reticle")
    res = client.submit_claim(rec)
    assert res.sync_status == "claimed"
    assert "application/x-www-form-urlencoded" in captured["content_type"]
    assert "ticket_id=T-999" in captured["body"]
    client.close()
    store.close()
