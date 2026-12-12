"""Offline tests with a fake LLM (no API key, no network). Run: python test_extractor.py"""
import json
import os
import tempfile

os.environ["EXTRACTOR_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import extractor as ex  # noqa: E402

GOOD = {"vendor_name": "Toko A", "invoice_number": "INV-1", "date": "2026-01-02", "currency": "IDR",
        "subtotal": 100000, "tax": 11000, "total": 111000,
        "items": [{"description": "x", "quantity": 2, "unit_price": 50000, "amount": 100000}]}


def make_file(content=b"fake-image-bytes-1"):
    f = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
    f.write(content)
    f.close()
    return f.name


def test_parse_json_fenced():
    assert ex.parse_json("```json\n" + json.dumps(GOOD) + "\n```")["total"] == 111000
    assert ex.parse_json("Here you go: " + json.dumps(GOOD))["vendor_name"] == "Toko A"


def test_retry_on_rate_limit_then_success_then_cache():
    calls, sleeps = [], []

    def fake(data, mime, model):
        calls.append(1)
        if len(calls) < 3:
            raise ex.RateLimited()
        return ex.LLMResult(json.dumps(GOOD), 500, 100)

    path = make_file(b"doc-A")
    r = ex.extract(path, "gemini", call=fake, sleep=sleeps.append)
    assert r.attempts == 3 and len(sleeps) == 2 and not r.cached and r.invoice.total == 111000
    r2 = ex.extract(path, "gemini", call=fake, sleep=sleeps.append)  # same file -> cache, no API call
    assert r2.cached and len(calls) == 3


def test_invalid_output_is_retried():
    outs = iter(["not json at all", json.dumps({**GOOD, "total": "abc"}), json.dumps(GOOD)])
    r = ex.extract(make_file(b"doc-B"), "gemini", call=lambda d, m, mo: ex.LLMResult(next(outs), 1, 1),
                   sleep=lambda s: None)
    assert r.attempts == 3


def test_non_retryable_error_stops_immediately():
    n = []

    def bad(d, m, mo):
        n.append(1)
        raise RuntimeError("API error 400: bad key")

    try:
        ex.extract(make_file(b"doc-C"), "gemini", call=bad, sleep=lambda s: None)
        assert False, "should raise"
    except RuntimeError as e:
        assert "bad key" in str(e) and len(n) == 1


def test_consistency_warnings():
    inv = ex.Invoice.model_validate({**GOOD, "total": 999})
    assert any("subtotal + tax" in w for w in ex.check_consistency(inv))
    assert ex.check_consistency(ex.Invoice.model_validate(GOOD)) == []


def test_stats_and_cost():
    r = ex.extract(make_file(b"doc-D"), "anthropic", call=lambda d, m, mo: ex.LLMResult(json.dumps(GOOD), 1_000_000, 0))
    assert abs(r.cost_usd - 1.0) < 1e-9  # 1M input tokens at the default $1/M
    assert ex.stats()["requests"] >= 1


def test_invoice_history_save_edit_delete():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1600), "white").save(buf, "PNG")
    data = buf.getvalue()
    inv = ex.Invoice.model_validate(GOOD)

    iid = ex.save_invoice("a.png", data, "image/png", inv)
    assert ex.save_invoice("a-again.png", data, "image/png", inv) == iid, "same file = same history entry"
    assert ex.count_invoices() >= 1 and ex.list_invoices(5)[0]["id"] == iid

    pv = ex.get_preview(iid)
    assert pv and len(pv) < len(data) and Image.open(io.BytesIO(pv)).width <= 1000, "downscaled preview stored"
    assert ex.save_invoice("doc.pdf", b"%PDF-fake", "application/pdf", inv) and \
        ex.get_preview(ex.save_invoice("doc.pdf", b"%PDF-fake", "application/pdf", inv)) is None, "PDFs: no preview"

    edited = ex.Invoice.model_validate({**GOOD, "vendor_name": "Toko B", "total": 222000})
    ex.update_invoice(iid, edited)
    rec = next(r for r in ex.list_invoices(50) if r["id"] == iid)
    assert rec["corrected"] and rec["invoice"].vendor_name == "Toko B" and rec["invoice"].total == 222000

    # delete removes entry + image + cached copy, so the same file is extracted fresh next time
    p = make_file(data)
    calls = []
    fake = lambda d, m, mo: (calls.append(1), ex.LLMResult(json.dumps(GOOD), 10, 5))[1]
    ex.extract(p, "gemini", call=fake)
    ex.extract(p, "gemini", call=fake)
    assert len(calls) == 1, "second run served from cache"
    ex.delete_invoice(iid)
    assert ex.get_preview(iid) is None and all(r["id"] != iid for r in ex.list_invoices(50))
    ex.extract(p, "gemini", call=fake)
    assert len(calls) == 2, "after delete the cached data is gone"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} tests passed")