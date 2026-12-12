# pikl: Invoice & Receipt Extractor

Upload an invoice or receipt (PNG / JPG / PDF) and get **validated, structured JSON** back, ready to download as CSV
or push to Google Sheets. Powered by the Gemini API (the Claude API is supported as an alternative provider), with retries, caching,
accuracy benchmarking and cost/latency tracking.

![pikl: extract page with the draggable desktop](docs/extract.png)

## What it does

- Extracts vendor, invoice number, date, currency, subtotal, tax, total and line items.
- Understands Indonesian and English layouts, including `Rp 1.250.000` style numbers.
- **Validates every output with Pydantic.** Malformed or invalid JSON is rejected and retried automatically.
- **Sanity checks**: flags results where items don't add up to the subtotal, or subtotal + tax ≠ total.
- **Quota-friendly**: results are cached by file hash (re-uploading costs nothing), and HTTP 429 / 5xx errors
  are retried with exponential backoff. Built for free-tier API limits.
- **Monitoring**: every call logs latency, attempts, tokens and estimated cost to SQLite; the app shows a usage tab.
- **Invoice history**: every extracted invoice is saved with a small image preview. Open it to see the original, preview its CSV, edit values or delete it (set `HIDE_HISTORY=1` on a public demo).
- **Integration**: send each result to any webhook, e.g. a Google Apps Script that appends a row to Google Sheets.
- **Light by design**: no local models, no OCR engine, no Docker. All AI work happens through the API.

## Deploy (Streamlit Community Cloud)

1. Push the repo to GitHub (never commit `.env` or `*.db`; both are in `.gitignore`).
2. Create the app from `app.py`, then add Secrets:

```toml
GEMINI_API_KEY = "your-key"
HIDE_HISTORY = "1"   # public demo: hide the History tab and don't store uploaded invoices
```

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env. Then add GEMINI_API_KEY (free key at https://aistudio.google.com/apikey)
streamlit run app.py
```

The API key is read from the server environment (`.env` locally, Secrets on Streamlit Cloud). It is never shown in the UI.

### Look

A retro desktop theme: grey bevelled windows with blue title bars, pixel icons, a sticky head bar and a full-screen layout.
The "My Desktop" window on the Extract page is interactive: icons and mini-windows can be dragged around (positions are
remembered in the browser), the `File` menu jumps between pages, dropping an item on the Trash removes it, and the
`↺` button resets the layout. This uses `st.html(..., unsafe_allow_javascript=True)`, so it needs Streamlit 1.68 or newer.

Fonts (Inter and Pixelify Sans, SIL Open Font License) are embedded from `assets/fonts/`, so nothing is loaded from an
external server. The theme lives in `app.py` (CSS block) and `.streamlit/config.toml`.

![Invoice history with image and CSV preview](docs/history.png)

### Logo

The pikl logo is `assets/logo.png` and appears in the sticky head bar. A file named `logo.svg`, `logo.jpg` or `logo.webp`
works too. If no logo file is found, the app shows the text "pikl" instead.

## Accuracy benchmark

```bash
python generate_samples.py   # creates 10 synthetic invoices + ground truth in samples/
python evaluate.py           # runs extraction and prints per-field accuracy, latency, cost
```

The sample invoices are synthetic (fictional vendors), so no real financial data is involved. To test on harder
input, add your own scans to `samples/` and an entry for each in `samples/truth.json`.

**Results** (Gemini 2.5 Flash-Lite, 10 synthetic invoices in Indonesian and English layouts):

| Metric | Value |
| --- | --- |
| Fields correct | **90 / 90 (100%)** |
| Avg latency per document | 9.4 s (includes retries after free-tier rate limits) |
| Avg attempts per document | 1.2 |

Caveat: these invoices are clean, computer-generated documents, so 100% is a best case. Real scans (blurry photos,
handwriting, crumpled receipts) will score lower, which is why the app runs consistency checks and lets you edit
results in History.

## Google Sheets integration

1. Create a Google Sheet → Extensions → Apps Script → paste `apps_script.gs` → Deploy as **Web app**
   (execute as you, access: anyone).
2. Put the web app URL in `WEBHOOK_URL` (in `.env` or Streamlit Secrets). Each result gets a **Send to webhook** button.

## Tests

```bash
python test_extractor.py   # offline: fake LLM, covers retry, cache, validation, cost math, history storage
python test_app.py         # offline UI test (Streamlit AppTest): tabs, history, edit, delete, usage, public-demo switch
```

## Project layout

| File | Purpose |
| --- | --- |
| `extractor.py` | Provider calls, validation, retry/backoff, cache, logging |
| `app.py` | Streamlit UI |
| `assets/` | The pikl logo and the embedded fonts (Inter, Pixelify Sans) |
| `evaluate.py` | Accuracy benchmark against ground truth |
| `generate_samples.py` | Creates the synthetic sample set |
| `apps_script.gs` | Google Sheets webhook receiver |
| `test_extractor.py` | Offline tests for the extraction logic |
| `test_app.py` | Offline tests for the UI |
| `docs/` | Screenshots used in this README |

## Design notes and trade-offs

- **REST instead of SDKs** keeps installs tiny and lets one function per provider swap models easily.
- **Temperature 0 + schema in prompt + Pydantic validation** gives predictable output; the retry loop handles the rest.
- **Cache keyed by file hash + provider + model**, so changing the model re-extracts, but repeating a run doesn't.
- Cost figures are **estimates** from token counts and configurable prices (`*_PRICE_IN/OUT` in `.env`); the Gemini
  free tier is shown as $0.
- Privacy: documents are sent to the chosen API provider. Don't upload sensitive documents you aren't allowed to share.