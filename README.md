# pikl

**AI invoice and receipt extractor (Pick and Pull).** Upload an invoice or receipt (PNG, JPG or PDF), and pikl reads it with the Gemini API, validates the result against a schema, and returns clean structured data you can edit, download as CSV, or send to Google Sheets.

![pikl: extract page with the draggable desktop](docs/extract.png)

## Features

- **Structured extraction** of vendor, invoice number, date, currency, subtotal, tax, total and line items, including Indonesian layouts and `Rp 1.250.000` style numbers.
- **Schema validation**: every answer is parsed into a Pydantic model. Malformed or invalid JSON is rejected and the call is retried.
- **Consistency checks**: results are flagged when line items don't add up to the subtotal, or subtotal + tax does not equal the total.
- **Quota-friendly**: results are cached by file hash (re-uploading the same file costs nothing), and rate-limit or server errors (429 / 5xx) are retried with exponential backoff. Built for free-tier API limits.
- **Usage tracking**: every call logs latency, attempts, tokens and an estimated cost to SQLite, shown on the Usage & cost tab.
- **Invoice history**: each extraction is saved with a small image preview. Open it to compare the original with its CSV, edit values, or delete it.
- **Google Sheets**: send any result to a webhook (an Apps Script that appends a row is included).
- **Light by design**: no local model, no OCR engine, no Docker. All AI work happens through the API.

## Screenshots

| Extract | History |
|---|---|
| ![Extract](docs/extract.png) | ![History](docs/history.png) |

## How it works

```
Upload file (PNG / JPG / PDF)
   -> hash the file, look it up in the SQLite cache
        |-- hit  -> return the cached result (no API call)
        |-- miss -> Gemini API (JSON-only output, temperature 0)
   -> parse + validate with Pydantic
        |-- invalid JSON or schema error -> retry (up to 5 attempts)
        |-- 429 / 5xx -> wait with exponential backoff, retry
        |-- valid -> run consistency checks -> log usage -> show result
   -> save to history (image preview + data), download CSV, or send to webhook
```

1. The file is sent to Gemini together with a prompt that defines the JSON schema.
2. The reply is parsed and validated by Pydantic (`Invoice` and `LineItem` models in `extractor.py`).
3. `check_consistency` compares items, subtotal, tax and total and returns warnings instead of silently trusting the model.
4. Every call is logged (attempts, latency, tokens, estimated cost), so quality and cost can be monitored.
5. The history tab lets a person correct any value, which is saved as an edited invoice.

## Tech stack

Python, Streamlit, Gemini API (plain REST with `requests`), Pydantic, SQLite, pandas, Pillow (image previews).

## Run locally

Requires Python 3.10+ and a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/egaphambali-cell/pikl.git
cd pikl
python -m venv venv
venv\Scripts\activate          # macOS / Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env         # macOS / Linux: cp .env.example .env
```

Edit `.env` and set your key:

```
GEMINI_API_KEY=your_key_here
```

Then start the app:

```bash
streamlit run app.py
```

The API key is read from the server environment and is never shown in the UI. For a public demo, set `HIDE_HISTORY=1` to hide the History tab and skip storing uploaded invoices, so visitors never see each other's documents.

## Evaluation

```bash
python generate_samples.py   # creates 10 synthetic invoices + ground truth in samples/
python evaluate.py           # runs extraction and prints per-field accuracy, latency and cost
```

| Metric | Result |
|---|---|
| Model | `gemini-2.5-flash-lite` |
| Test invoices | 10 (synthetic, Indonesian and English layouts) |
| Fields correct | 90 / 90 (100%) |
| Average time per document | 9.4 s (includes retries after free-tier rate limits) |
| Average attempts per document | 1.2 |

Note: the samples are clean, computer-generated documents with fictional vendors, so 100% is a best case. Blurry photos, handwriting and crumpled receipts will score lower. This is a single run over 10 documents, so treat it as a smoke test rather than a benchmark. To try harder input, add your own scans to `samples/` and an entry for each in `samples/truth.json`.

## Tests

```bash
python test_extractor.py   # offline, fake LLM: retry, cache, validation, cost math, history storage
python test_app.py         # offline UI test (Streamlit AppTest): tabs, history, edit, delete, usage, public-demo switch
```

## Google Sheets integration

1. Create a Google Sheet, open Extensions > Apps Script, paste `apps_script.gs`, and deploy it as a **Web app** (execute as you, access: anyone).
2. Put the web app URL in `WEBHOOK_URL` (in `.env` or Streamlit Secrets). Each result then gets a **Send to webhook** button.

## Project structure

```
app.py                 Streamlit UI (extract, history, usage tabs, draggable desktop)
extractor.py           Gemini call, Pydantic models, retry/backoff, cache, usage logging
evaluate.py            Accuracy benchmark against samples/truth.json
generate_samples.py    Creates the synthetic sample invoices
apps_script.gs         Google Sheets webhook receiver
test_extractor.py      Offline tests for the extraction logic
test_app.py            Offline tests for the UI
samples/               10 synthetic invoices + ground truth
assets/                Logo and embedded fonts (Inter, Pixelify Sans)
docs/                  Screenshots
.streamlit/            Theme configuration
```

## UI

A retro desktop theme: grey bevelled windows, pixel icons and a sticky head bar. The "My Desktop" window on the Extract page is interactive (drag icons and mini-windows, use the File menu to switch pages, drop items on the Trash, reset with the arrow button). It uses `st.html` with JavaScript, so it needs Streamlit 1.68 or newer. Fonts are embedded from `assets/fonts/`, so nothing is loaded from an external server.

## Design decisions and limitations

- **Plain REST instead of an SDK** keeps installs small and makes it easy to swap the model or provider.
- **Temperature 0, schema in the prompt, Pydantic validation** gives predictable output; the retry loop handles the rest.
- **Cache key is file hash + provider + model**, so changing the model re-extracts but repeating a run doesn't.
- **Consistency checks warn, they don't fix.** A wrong number that still adds up will not be caught, which is why every result can be reviewed and edited in History.
- **Tested on synthetic data only.** Accuracy on real, messy scans has not been measured.
- **PDFs have no image preview** in History, and multi-page documents are sent as a single file.
- **Cost figures are estimates** from token counts and configurable prices (`*_PRICE_IN/OUT`); the Gemini free tier is shown as $0.
- **Free-tier limits** are small, so the number of documents per day is limited.
- **Privacy**: documents are sent to the API provider. Don't upload sensitive documents you aren't allowed to share.

## Roadmap

- Evaluate on real scans and photos, not only synthetic invoices
- Batch export of the whole history as one CSV
- Optional second provider for comparison (the Claude API call already exists in `extractor.py`)
- Hosted demo

## Author

Built by Ega Hambali. [GitHub](https://github.com/egaphambali-cell)
