"""Offline budget tests. Network transport and canonical ledger are both replaced."""
import contextlib
import datetime as dt
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import billing


def fixture_ledger(path):
    """Isolated fixture. Its HTTP transport is always mocked."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.close(fd)
    with contextlib.closing(sqlite3.connect(path)) as con:
        con.executescript("""
        CREATE TABLE controls(identity TEXT PRIMARY KEY, stopped TEXT NOT NULL DEFAULT '');
        CREATE TABLE calls(
          id INTEGER PRIMARY KEY, started INTEGER NOT NULL, finished INTEGER, purpose TEXT NOT NULL,
          status TEXT NOT NULL CHECK (status IN ('reserved','settled','uncertain')),
          reserve_nano INTEGER NOT NULL, cost_nano INTEGER, tariff TEXT NOT NULL,
          hit INTEGER, miss INTEGER, output INTEGER, tier TEXT, cause TEXT);
        """)
        con.execute("INSERT INTO controls(identity) VALUES (?)", (billing.BOOK_ID,))
        con.commit()


class BudgetTests(unittest.TestCase):
    msg = [{"role":"user", "content":"测试"}]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "budget.sqlite3"
        fixture_ledger(self.path)
        self.patch("LEDGER", self.path)
        self.patch("VERIFIED_ON", dt.datetime.now(billing.CST).date())
        self.config = {"MODEL_CALLS_ENABLED":"1", "DEEPSEEK_API_KEY":"fixture"}
        self.patch("_config", lambda:self.config)
        self.response = {
            "model":billing.MODEL, "created":int(time.time()), "choices":[{"message":{"content":"回答"},"finish_reason":"stop"}],
            "usage":dict(prompt_tokens=100, completion_tokens=5, total_tokens=105,
                         prompt_cache_hit_tokens=20, prompt_cache_miss_tokens=80)}
        self.sent = 0
        self.models = [{"id":billing.MODEL,"context_window":billing.CONTEXT}]
        self.patch("_http",self.transport)

    def patch(self, name, value):
        ctx = patch.object(billing, name, value)
        ctx.start()
        self.addCleanup(ctx.stop)

    def transport(self, path, key, payload=None):
        if path == "/models":
            return {"data":self.models}
        self.assertEqual(path, "/chat/completions")
        self.assertEqual(payload["model"], billing.MODEL)
        self.assertEqual(payload["thinking"], {"type":"disabled"})
        self.assertNotIn("tools", payload)
        self.assertFalse(payload["stream"])
        self.sent += 1
        s = billing.summary()
        self.assertGreater(float(s["reserved_cny"]), 2)
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response

    def test_settles_actual_usage(self):
        self.patch("_tier",lambda *_:billing.QUIET)
        self.assertEqual(billing.chat(self.msg), "回答")
        s = billing.summary()
        self.assertEqual(s["settled_cny"],"0.000100400")
        self.assertEqual(s["reserved_cny"],"0.000000000")
        self.assertEqual(s["remaining_cny"],"23.999899600")

    def test_invalid_usage_charged_worst_case(self):
        self.response["usage"]["total_tokens"] = 2
        billing.chat(self.msg,max_tokens=400)
        s = billing.summary()
        self.assertEqual(float(s["uncertain_cny"]),(billing.CONTEXT*2000+400*8000)/billing.NANO)

    def test_timeout_retry_makes_a_new_reservation(self):
        self.response = TimeoutError()
        for i in range(2):
            with self.assertRaisesRegex(billing.BillingError,"超时"):
                billing.chat(self.msg)
            self.assertEqual(billing.summary()["calls"],i+1)
        self.assertEqual(self.sent,2)
        self.assertGreater(float(billing.summary()["conservative_cny"]),4.2)

    def test_killed_process_leaves_a_durable_reservation(self):
        self.response = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            billing.chat(self.msg)
        self.assertGreater(float(billing.summary()["reserved_cny"]),2)
        with self.assertRaisesRegex(billing.BillingError, "中断"):
            billing.chat(self.msg)
        self.assertEqual(self.sent,1)

    def test_limits_count_history_across_instances(self):
        self.config.update(APP_ENV="production", PRODUCTION_LIFETIME_CAP_CNY="2.5")
        self.response.pop("usage")
        billing.chat(self.msg)
        with self.assertRaisesRegex(billing.BillingError,"预算"):
            billing.chat(self.msg)
        self.assertEqual(self.sent,1)

    def test_auth_error_persists_block_and_cost(self):
        self.response = HTTPError(billing.HOST,401,"Unauthorized",{},None)
        with self.assertRaisesRegex(billing.BillingError,"鉴权"):
            billing.chat(self.msg)
        with self.assertRaisesRegex(billing.BillingError, "暂停"):
            billing.chat(self.msg)
        self.assertEqual(self.sent,1)
        self.assertGreater(float(billing.summary()["uncertain_cny"]),2)

    def test_wrong_model_preflight_and_postflight(self):
        self.models.clear()
        with self.assertRaisesRegex(billing.BillingError,"未列出"):
            billing.chat(self.msg)
        self.assertEqual(self.sent,0)
        self.assertEqual(billing.summary()["calls"],0)

    def test_wrong_returned_model(self):
        self.response["model"] = "unexpected"
        with self.assertRaisesRegex(billing.BillingError,"型号不符"):
            billing.chat(self.msg)
        self.assertGreater(float(billing.summary()["uncertain_cny"]),2)

    def test_prod_requires_explicit_lifetime_cap(self):
        self.config["APP_ENV"] = "production"
        for value in ["","NaN","30","-1","0"]:
            self.config["PRODUCTION_LIFETIME_CAP_CNY"] = value
            with self.assertRaisesRegex(billing.BillingError,"预算"):
                billing.chat(self.msg)
        self.assertEqual(self.sent,0)

    def test_missing_ledgers_are_never_created(self):
        self.path.unlink()
        with self.assertRaisesRegex(billing.BillingError,"恢复"):
            billing.chat(self.msg)
        self.assertFalse(self.path.exists())

    def test_concurrent_request_cannot_enter(self):
        with billing._exclusive():
            with self.assertRaisesRegex(billing.BillingError,"另一条"):
                billing.chat(self.msg)
        self.assertEqual(self.sent,0)

    def test_uses_peak_across_boundary(self):
        a = dt.datetime(2026,11,23,8,59,tzinfo=billing.CST).timestamp()
        self.assertEqual(billing._tier(a,a+120),billing.PEAK)
        self.assertEqual(billing._tier(a,a+15),billing.QUIET)

    def test_refuses_stale_pricing_and_nontext_messages(self):
        self.patch("VERIFIED_ON",dt.date(2020,1,1))
        with self.assertRaisesRegex(billing.BillingError,"到期"):
            billing.chat(self.msg)
        with self.assertRaisesRegex(billing.BillingError,"文本"):
            billing.chat([dict(role="user",content=[dict(url="https://example.invalid")])])
        self.assertEqual(self.sent,0)

    def test_provider_bound_breach_halts_future_requests(self):
        self.response["usage"]["completion_tokens"] = 1001
        with self.assertRaisesRegex(billing.BillingError,"上界"):
            billing.chat(self.msg,max_tokens=1000)
        self.assertIn("上界",billing.summary()["stopped"])
        with self.assertRaisesRegex(billing.BillingError,"暂停"):
            billing.chat(self.msg)
        self.assertEqual(self.sent,1)
