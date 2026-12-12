"""Core logic: send an invoice/receipt to an LLM API and get back validated JSON.

Designed to be light on the local machine (all AI work happens in the cloud) and
gentle on free-tier quotas (SQLite cache + retry with backoff on HTTP 429/5xx).
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests
from pydantic import BaseModel, Field, ValidationError

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DB_PATH = os.getenv("EXTRACTOR_DB", "extractions.db")

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class LineItem(BaseModel):
    description: str
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class Invoice(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    date: Optional[str] = Field(None, description="YYYY-MM-DD")
    currency: Optional[str] = Field(None, description="ISO code, e.g. IDR, USD")
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    items: list[LineItem] = Field(default_factory=list)


PROMPT = """You extract data from invoices and receipts (Indonesian or English).
Return ONLY one JSON object with exactly these keys:
vendor_name, invoice_number, date, currency, subtotal, tax, total, items.
Rules:
- date must be YYYY-MM-DD.
- currency is an ISO 4217 code (IDR for "Rp").
- All amounts are plain numbers: no currency symbol, no thousand separators.
  Indonesian "1.250.000" means 1250000. "12,5" means 12.5.
- items is a list of objects: description, quantity, unit_price, amount.
- Use null for anything that is not printed on the document. Never guess.
"""

# --------------------------------------------------------------------------- #
# Providers (plain REST, so no heavy SDKs to install)
# --------------------------------------------------------------------------- #


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int


class RateLimited(Exception):
    def __init__(self, retry_after: Optional[float] = None):
        super().__init__("rate limited")
        self.retry_after = retry_after


def _read_file(path: str) -> tuple[bytes, str]:
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    return Path(path).read_bytes(), mime


def _check(resp: requests.Response) -> None:
    if resp.status_code == 429 or resp.status_code >= 500:
        ra = resp.headers.get("retry-after")
        raise RateLimited(float(ra) if ra and ra.isdigit() else None)
    if resp.status_code >= 400:
        raise RuntimeError(f"API error {resp.status_code}: {resp.text[:300]}")


def _missing(name: str):
    raise RuntimeError(f"{name} is not set. Put it in the .env file (no quotes) or the environment.")


def call_gemini(data: bytes, mime: str, model: str) -> LLMResult:
    key = os.getenv("GEMINI_API_KEY") or _missing("GEMINI_API_KEY")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{
            "parts": [
                {"text": PROMPT},
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=90)
    _check(r)
    j = r.json()
    try:
        text = j["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        raise RuntimeError(f"Unexpected Gemini response: {str(j)[:300]}")
    u = j.get("usageMetadata", {})
    return LLMResult(text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0))


def call_anthropic(data: bytes, mime: str, model: str) -> LLMResult:
    key = os.getenv("ANTHROPIC_API_KEY") or _missing("ANTHROPIC_API_KEY")
    kind = "document" if mime == "application/pdf" else "image"
    block = {
        "type": kind,
        "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()},
    }
    body = {
        "model": model,
        "max_tokens": 2000,
        "temperature": 0,
        "messages": [{"role": "user", "content": [block, {"type": "text", "text": PROMPT}]}],
    }
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    r = requests.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=90)
    _check(r)
    j = r.json()
    text = "".join(b.get("text", "") for b in j.get("content", []))
    u = j.get("usage", {})
    return LLMResult(text, u.get("input_tokens", 0), u.get("output_tokens", 0))


PROVIDERS: dict[str, Callable[[bytes, str, str], LLMResult]] = {
    "gemini": call_gemini,
    "anthropic": call_anthropic,
}
DEFAULT_MODELS = {
    "gemini": os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite"),
    "anthropic": os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"),
}
# Estimated USD per 1M tokens (input, output). Free tier = 0. Override in .env if prices change.
PRICES = {
    "gemini": (float(os.getenv("GEMINI_PRICE_IN", "0")), float(os.getenv("GEMINI_PRICE_OUT", "0"))),
    "anthropic": (float(os.getenv("ANTHROPIC_PRICE_IN", "1")), float(os.getenv("ANTHROPIC_PRICE_OUT", "5"))),
}

# --------------------------------------------------------------------------- #
# Cache + log (SQLite)
# --------------------------------------------------------------------------- #


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY, ts REAL, filename TEXT, provider TEXT, model TEXT,
        file_hash TEXT, ok INTEGER, cached INTEGER, attempts INTEGER,
        latency_s REAL, input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL,
        result_json TEXT, error TEXT)""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_hash ON runs(file_hash, provider, model, ok)")
    con.execute("""CREATE TABLE IF NOT EXISTS invoices(
        id INTEGER PRIMARY KEY, created REAL, updated REAL, filename TEXT, file_hash TEXT UNIQUE,
        preview BLOB, result_json TEXT, corrected INTEGER DEFAULT 0)""")
    return con


def _log(**kw) -> None:
    with _db() as con:
        cols = ",".join(kw)
        con.execute(f"INSERT INTO runs({cols}) VALUES({','.join('?' * len(kw))})", list(kw.values()))


def _cached(file_hash: str, provider: str, model: str) -> Optional[str]:
    with _db() as con:
        row = con.execute(
            "SELECT result_json FROM runs WHERE file_hash=? AND provider=? AND model=? AND ok=1 "
            "AND cached=0 AND result_json IS NOT NULL ORDER BY id DESC LIMIT 1", (file_hash, provider, model)).fetchone()
    return row[0] if row else None


def stats() -> dict:
    with _db() as con:
        row = con.execute(
            "SELECT COUNT(*), SUM(ok), SUM(cached), AVG(CASE WHEN cached=0 THEN latency_s END), "
            "SUM(cost_usd), AVG(CASE WHEN cached=0 THEN cost_usd END), AVG(attempts) FROM runs").fetchone()
    n, ok, cached, lat, cost, avg_cost, att = row
    return {"requests": n or 0, "succeeded": ok or 0, "served_from_cache": cached or 0,
            "avg_latency_s": round(lat or 0, 2), "total_cost_usd": round(cost or 0, 6),
            "avg_cost_per_doc_usd": round(avg_cost or 0, 6), "avg_attempts": round(att or 0, 2)}


def make_preview(data: bytes, mime: str) -> Optional[bytes]:
    """Small JPEG copy (max 1000 px) of an uploaded image, so history stays light. PDFs have no preview."""
    if not (mime or "").startswith("image/"):
        return None
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        im = im.convert("RGB")
        im.thumbnail((1000, 1000))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        return buf.getvalue()
    except Exception:
        return None


def save_invoice(filename: str, data: bytes, mime: str, inv: Invoice) -> int:
    """Add one invoice to the history (one entry per distinct file). Returns its id."""
    fh = hashlib.sha256(data).hexdigest()
    with _db() as con:
        row = con.execute("SELECT id FROM invoices WHERE file_hash=?", (fh,)).fetchone()
        if row:
            return row[0]
        now = time.time()
        cur = con.execute(
            "INSERT INTO invoices(created, updated, filename, file_hash, preview, result_json, corrected) "
            "VALUES(?,?,?,?,?,?,0)", (now, now, filename, fh, make_preview(data, mime), inv.model_dump_json()))
        return cur.lastrowid


def count_invoices() -> int:
    with _db() as con:
        return con.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]


def list_invoices(limit: int = 20) -> list[dict]:
    """Newest first, without the image data (use get_preview for that)."""
    with _db() as con:
        rows = con.execute("SELECT id, created, updated, filename, corrected, preview IS NOT NULL, result_json "
                           "FROM invoices ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": i, "created": c, "updated": u, "filename": fn, "corrected": bool(cor), "has_preview": bool(hp),
             "invoice": Invoice.model_validate_json(rj)} for i, c, u, fn, cor, hp, rj in rows]


def get_preview(invoice_id: int) -> Optional[bytes]:
    with _db() as con:
        row = con.execute("SELECT preview FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    return row[0] if row else None


def update_invoice(invoice_id: int, inv: Invoice) -> None:
    with _db() as con:
        con.execute("UPDATE invoices SET result_json=?, corrected=1, updated=? WHERE id=?",
                    (inv.model_dump_json(), time.time(), invoice_id))


def delete_invoice(invoice_id: int) -> None:
    """Remove the invoice, its preview image, and the cached copy of its extracted data (usage stats are kept)."""
    with _db() as con:
        row = con.execute("SELECT file_hash FROM invoices WHERE id=?", (invoice_id,)).fetchone()
        con.execute("DELETE FROM invoices WHERE id=?", (invoice_id,))
        if row:
            con.execute("UPDATE runs SET result_json=NULL WHERE file_hash=?", (row[0],))


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #


def parse_json(text: str) -> dict:
    """Parse model output; tolerate ```json fences or stray text around the object."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, flags=re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def check_consistency(inv: Invoice) -> list[str]:
    """Cheap sanity checks that flag likely extraction mistakes."""
    warnings = []
    s = sum(i.amount for i in inv.items if i.amount is not None)
    if inv.items and inv.subtotal is not None and abs(s - inv.subtotal) > max(1.0, 0.01 * inv.subtotal):
        warnings.append(f"Sum of items ({s:g}) differs from subtotal ({inv.subtotal:g})")
    if None not in (inv.subtotal, inv.tax, inv.total) and abs(inv.subtotal + inv.tax - inv.total) > max(1.0, 0.01 * inv.total):
        warnings.append("subtotal + tax does not equal total")
    if inv.total is None:
        warnings.append("No total found")
    return warnings


@dataclass
class Extraction:
    invoice: Invoice
    warnings: list[str]
    cached: bool
    attempts: int
    latency_s: float
    input_tokens: int
    output_tokens: int
    cost_usd: float


def extract(path: str, provider: str = "gemini", model: Optional[str] = None,
            max_attempts: int = 5, sleep: Callable[[float], None] = time.sleep,
            call: Optional[Callable[[bytes, str, str], LLMResult]] = None) -> Extraction:
    """Extract one document. Cached by file hash so re-runs never spend quota twice."""
    model = model or DEFAULT_MODELS[provider]
    call = call or PROVIDERS[provider]
    data, mime = _read_file(path)
    fh = hashlib.sha256(data).hexdigest()
    name = os.path.basename(path)
    t0 = time.time()

    hit = _cached(fh, provider, model)
    if hit:
        inv = Invoice.model_validate_json(hit)
        _log(ts=t0, filename=name, provider=provider, model=model, file_hash=fh, ok=1, cached=1,
             attempts=0, latency_s=0, input_tokens=0, output_tokens=0, cost_usd=0, result_json=hit, error=None)
        return Extraction(inv, check_consistency(inv), True, 0, 0.0, 0, 0, 0.0)

    in_tok = out_tok = 0
    last_err = "unknown error"
    for attempt in range(1, max_attempts + 1):
        try:
            res = call(data, mime, model)
            in_tok += res.input_tokens
            out_tok += res.output_tokens
            inv = Invoice.model_validate(parse_json(res.text))  # validation: bad shape -> retry
            p_in, p_out = PRICES.get(provider, (0, 0))
            cost = (in_tok * p_in + out_tok * p_out) / 1_000_000
            latency = time.time() - t0
            _log(ts=t0, filename=name, provider=provider, model=model, file_hash=fh, ok=1, cached=0,
                 attempts=attempt, latency_s=latency, input_tokens=in_tok, output_tokens=out_tok,
                 cost_usd=cost, result_json=inv.model_dump_json(), error=None)
            return Extraction(inv, check_consistency(inv), False, attempt, latency, in_tok, out_tok, cost)
        except RateLimited as e:
            last_err = "rate limited / server busy"
            sleep(e.retry_after or min(60, 2 ** attempt * 2))  # 4s, 8s, 16s, 32s, 60s
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = f"invalid model output: {str(e)[:120]}"
        except RuntimeError as e:  # non-retryable API error (bad key, bad model name...)
            last_err = str(e)
            break
    _log(ts=t0, filename=name, provider=provider, model=model, file_hash=fh, ok=0, cached=0,
         attempts=attempt, latency_s=time.time() - t0, input_tokens=in_tok, output_tokens=out_tok,
         cost_usd=0, result_json=None, error=last_err)
    raise RuntimeError(f"Extraction failed after {attempt} attempt(s): {last_err}")


def send_webhook(url: str, inv: Invoice, filename: str) -> int:
    """POST the extracted JSON to any webhook (e.g. a Google Apps Script that appends a Sheets row)."""
    payload = {"filename": filename, **inv.model_dump()}
    r = requests.post(url, json=payload, timeout=30)
    return r.status_code