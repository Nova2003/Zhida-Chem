"""DeepSeek Flash gateway. All billable traffic uses one durable, operator-owned ledger."""
import argparse
import contextlib
import datetime as dt
import decimal
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import ssl
import time
from urllib import error, request

ROOT = Path(__file__).resolve().parent
LEDGER = ROOT / "data" / "budget.sqlite3"
MODEL = "deepseek-flash"
HOST = "https://api.deepseek.com"
BOOK_ID = "zhida-organic-development-2026-11-23"
NANO = 10**9
CAP = 24 * NANO
CONTEXT = 1_048_576
TARIFF = "2026-11-23-flash-cny"
VERIFIED_ON = dt.date(2026, 11, 23)
CST = dt.timezone(dt.timedelta(hours=8))
# Integer nanoyuan per token, in the order hit, miss, completion.
QUIET = (20, 1000, 4000)
PEAK = (40, 2000, 8000)


class BillingError(RuntimeError):
    """A safe, user-facing error without prompts, credentials or raw provider bodies."""


def _config():
    result = {}
    if os.environ.get("APP_ENV") != "production" and (ROOT / ".env").is_file():
        for line in (ROOT / ".env").read_text().splitlines():
            name, separator, value = line.partition("=")
            if separator:
                result[name.strip()] = value.strip().strip("'\"")
    result.update(os.environ)
    return result


def _connect():
    if not LEDGER.is_file():
        raise BillingError("尚未安装原开发预算台账。请从持账主机恢复最新台账。")
    con = sqlite3.connect(LEDGER.as_uri() + "?mode=rw", uri=True, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        installed = con.execute("SELECT name FROM sqlite_master WHERE name='authority'").fetchone()
        if installed:
            target = con.execute("SELECT host FROM authority").fetchone()[0]
            hostfile = LEDGER.parent / "budget-host-id"
            if not hostfile.is_file() or hostfile.read_text().strip() != target:
                raise ValueError()
        if con.execute("SELECT identity FROM controls").fetchone()[0] != BOOK_ID:
            raise ValueError()
    except (sqlite3.Error, ValueError, TypeError):
        con.close()
        raise BillingError("预算台账标识或结构异常，已暂停模型调用。") from None
    return con


def _money(n):
    return f"{decimal.Decimal(n) / NANO:.9f}"


def _totals(con):
    return {r[0]: r[1] for r in con.execute("""
        SELECT status, SUM(CASE WHEN status='settled' THEN cost_nano ELSE reserve_nano END)
        FROM calls GROUP BY status""")}


def _cap(settings):
    if settings.get("APP_ENV") != "production":
        return CAP
    try:
        n = decimal.Decimal(settings.get("PRODUCTION_LIFETIME_CAP_CNY", ""))
        if n.is_finite() and 0 <= n <= 24:
            return int(n * NANO)
    except decimal.InvalidOperation:
        pass
    return 0


def summary():
    result = dict(model=MODEL, settled_cny=_money(0), uncertain_cny=_money(0), reserved_cny=_money(0),
                  conservative_cny=_money(0), remaining_cny=_money(0), buffer_cny="6.00", calls=0)
    try:
        with contextlib.closing(_connect()) as con:
            balances = _totals(con)
            cap = _cap(_config())
            result.update(settled_cny=_money(balances.get("settled", 0)),
                          uncertain_cny=_money(balances.get("uncertain", 0)),
                          reserved_cny=_money(balances.get("reserved", 0)),
                          conservative_cny=_money(sum(balances.values())),
                          remaining_cny=_money(max(0, cap - sum(balances.values()))),
                          calls=con.execute("SELECT COUNT(*) FROM calls").fetchone()[0],
                          stopped=con.execute("SELECT stopped FROM controls").fetchone()[0])
    except BillingError as exc:
        result["stopped"] = str(exc)
    return result


def display_status():
    settings=_config()
    if settings.get("MODEL_CALLS_ENABLED") != "1" or not settings.get("DEEPSEEK_API_KEY"):
        return "模型调用关闭"
    ledger=summary()
    if ledger["stopped"]: return "模型调用已暂停"
    if decimal.Decimal(ledger["reserved_cny"])>0: return "有请求正在预留或待核对"
    if decimal.Decimal(ledger["remaining_cny"])<=0: return "可用预算已用完"
    return "按次预留费用"


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise BillingError("供应商地址重定向，已拒绝转发凭据。")


def _http(path, key, payload=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = request.Request(HOST + path, data=data, headers={"Authorization": "Bearer " + key,
                          "Content-Type": "application/json", "Accept": "application/json"})
    # Prefer the platform's trusted CA if framework Python has no configured CA bundle.
    ssl_context = ssl.create_default_context()
    if not ssl_context.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
        ssl_context.load_verify_locations("/etc/ssl/cert.pem")
    client = request.build_opener(_NoRedirect(), request.HTTPSHandler(context=ssl_context))
    with client.open(req, timeout=65) as resp:
        return json.loads(resp.read(2_000_000))


@contextlib.contextmanager
def _exclusive():
    with open(LEDGER.parent / "budget.lock", "a+b") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BillingError("另一条模型请求正在处理，请稍后再试。") from None
        yield


def _stop(con, reason):
    with con:
        con.execute("UPDATE controls SET stopped=?", (reason,))


def _network_error(exc):
    if isinstance(exc, BillingError):
        return str(exc)
    if isinstance(exc, error.HTTPError):
        labels = {400: "参数或模型不受支持", 401: "供应商鉴权失败", 402: "供应商余额不足",
                  403: "供应商拒绝访问", 404: "供应商未提供所请求的接口或模型", 422: "供应商拒绝参数",
                  429: "供应商限流", 503: "供应商服务繁忙"}
        return f"HTTP {exc.code} · " + labels.get(exc.code, "供应商服务错误")
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ssl.SSLError):
        return "供应商 TLS 证书或连接校验失败"
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "连接供应商超时"
    if isinstance(reason, socket.gaierror):
        return "供应商域名解析失败"
    if isinstance(exc, (KeyError, ValueError, TypeError)):
        return "供应商响应格式异常"
    return "连接供应商失败"


def _discover(con, key):
    try:
        rows = _http("/models", key)["data"]
        selected = next((r for r in rows if r.get("id") == MODEL), None)
        if not selected:
            raise BillingError("账户可用模型列表未列出授权的 deepseek-flash。")
        context = selected.get("context_window", CONTEXT)
        if type(context) is not int or context < 1 or context > CONTEXT:
            raise BillingError("模型上下文规格已变化，需要重新核价。")
    except Exception as exc:
        msg = _network_error(exc)
        if isinstance(exc, BillingError) or getattr(exc, "code", None) in (401, 402, 403, 404):
            _stop(con, msg)
        raise BillingError("模型可用性检查失败：" + msg) from None


def _reserve(con, maximum, purpose, cap):
    with con:
        con.execute("BEGIN IMMEDIATE")
        if sum(_totals(con).values()) + maximum > cap:
            raise BillingError("本次最高预留将超过可用预算，请继续使用本地资料。")
        return con.execute("""
            INSERT INTO calls(started,purpose,status,reserve_nano,tariff) VALUES(?,?,'reserved',?,?)
        """, (int(time.time()), purpose, maximum, TARIFF)).lastrowid


def _usage(raw, limit):
    if not isinstance(raw, dict):
        return None
    keys = ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens",
            "prompt_tokens", "total_tokens")
    if any(type(raw.get(k)) is not int or raw[k] < 0 for k in keys):
        return None
    hit, miss, output, prompt, total = [raw[k] for k in keys]
    if hit + miss != prompt or total != prompt + output or prompt > CONTEXT or output > limit:
        return None
    return (hit, miss, output)


def _tier(start, end):
    """Weekday holidays can only reduce this estimate. Boundaries use the higher rate."""
    a = dt.datetime.fromtimestamp(start, CST)
    b = dt.datetime.fromtimestamp(end, CST)
    if a.date() != b.date() or end < start:
        return PEAK
    if a.weekday() < 5:
        minutes = (a.hour * 60 + a.minute, b.hour * 60 + b.minute)
        if any(minutes[0] < upper and minutes[1] >= lower for lower, upper in [(540,720),(840,1080)]):
            return PEAK
    return QUIET


def _uncertain(con, call_id, reason):
    with con:
        con.execute("UPDATE calls SET status='uncertain',finished=?,cause=? WHERE id=?",
                    (int(time.time()), reason, call_id))


def chat(messages, *, max_tokens=1000, json_mode=False, purpose="qa"):
    if type(max_tokens) is not int or not 1 <= max_tokens <= 4096:
        raise BillingError("请求输出上限必须在 1 至 4096 tokens 之间。")
    if (not isinstance(messages, list) or not 1 <= len(messages) <= 32 or
        any(not isinstance(m, dict) or set(m) != {"role", "content"} or
            m["role"] not in ("user","system","assistant") or not isinstance(m["content"],str)
            for m in messages) or sum(len(m["content"].encode()) for m in messages) > 160_000):
        raise BillingError("仅接受有限长度的文本消息。")
    if not isinstance(purpose,str) or not re.fullmatch("[a-z0-9_-]{1,32}", purpose):
        raise BillingError("请求类型无效。")
    settings = _config()
    key = settings.get("DEEPSEEK_API_KEY", "")
    if settings.get("MODEL_CALLS_ENABLED") != "1" or not key:
        raise BillingError("模型服务尚未启用或缺少服务端配置。")
    today = dt.datetime.now(CST).date()
    if abs((today - VERIFIED_ON).days) > 30:
        raise BillingError("价格核验已经到期，请维护者重新核实官方价格及上下文上限。")
    payload = dict(model=MODEL, messages=messages, thinking={"type": "disabled"},
                   max_tokens=max_tokens, stream=False)
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    cap = _cap(settings)
    # Entire advertised context at peak miss price also covers chat formatting overhead.
    maximum = CONTEXT * PEAK[1] + max_tokens * PEAK[2]
    with contextlib.closing(_connect()) as con, _exclusive():
        stopped = con.execute("SELECT stopped FROM controls").fetchone()[0]
        if stopped:
            raise BillingError("模型调用已暂停：" + stopped)
        if con.execute("SELECT 1 FROM calls WHERE status='reserved' LIMIT 1").fetchone():
            raise BillingError("上次调用中断，已保留最高费用。维护者需先确认请求已终止。")
        if sum(_totals(con).values()) + maximum > cap:
            raise BillingError("本次最高预留将超过可用预算，请继续使用本地资料。")
        _discover(con, key)
        call_id = _reserve(con, maximum, purpose, cap)
        start = int(time.time())
        try:
            result = _http("/chat/completions", key, payload)
            if result.get("model") != MODEL:
                _stop(con, "供应商返回的模型名与授权型号不符。")
                raise BillingError("供应商返回的模型名与授权型号不符。")
            raw_usage = result.get("usage")
            if isinstance(raw_usage, dict) and any(
                type(raw_usage.get(k)) is int and raw_usage[k] > ceiling
                for k, ceiling in (("prompt_tokens", CONTEXT), ("completion_tokens", max_tokens))
            ):
                _stop(con, "供应商报告的用量超过核定上界，需要重新核价。")
                raise BillingError("供应商报告的用量超过核定上界。")
            usage = _usage(raw_usage, max_tokens)
            end = int(time.time())
            if usage is None:
                _uncertain(con, call_id, "缺少可靠 usage")
            else:
                created = result.get("created")
                # Use the provider clock as a cross-check at tariff boundaries.
                rates = PEAK
                if type(created) is int and abs(created - start) < 300:
                    rates = _tier(min(start, created) - 60, max(end, created) + 60)
                cost = sum(n * rate for n, rate in zip(usage, rates))
                with con:
                    con.execute("""
                        UPDATE calls SET status='settled',finished=?,cost_nano=?,hit=?,miss=?,output=?,tier=?
                        WHERE id=?""", (end,cost,*usage,"peak" if rates==PEAK else "quiet",call_id))
        except Exception as exc:
            msg = _network_error(exc)
            _uncertain(con, call_id, msg)
            if getattr(exc, "code", None) in (400, 401, 402, 403, 404, 422):
                _stop(con, msg)
            raise BillingError(msg + "。本次已按最高预留记账。") from None
        choice = (result.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        if choice.get("finish_reason") != "stop" or not isinstance(content, str) or not content.strip():
            raise BillingError("模型回答不完整，请缩小问题范围。")
        return content


def main():
    parser = argparse.ArgumentParser(description="费用台账本机维护")
    parser.add_argument("command", choices=("summary","smoke","close-interrupted","resume"))
    args = parser.parse_args()
    if args.command == "summary":
        print(json.dumps(summary(), ensure_ascii=False, indent=2))
    elif args.command == "smoke":
        text = chat([{"role":"user","content":"请只回答数字 4：二加二等于几？"}],
                    max_tokens=16, purpose="connectivity")
        print("Flash 连通成功。" if "4" in text else "Flash 已应答，连通测试内容需核对。")
    else:
        with contextlib.closing(_connect()) as con, _exclusive(), con:
            if args.command == "close-interrupted":
                con.execute("""UPDATE calls SET status='uncertain',finished=?,cause='本机维护者确认中断'
                               WHERE status='reserved'""", (int(time.time()),))
            else:
                stopped = con.execute("SELECT stopped FROM controls").fetchone()[0]
                if stopped.startswith("台账已移交"):
                    raise BillingError("此主机已永久交出付费权限，请使用现任持账主机。")
                con.execute("UPDATE controls SET stopped=''")
        print("台账控制状态已更新，历史成本已保留。")


if __name__ == "__main__":
    try:
        main()
    except BillingError as exc:
        raise SystemExit(str(exc)) from None
