"""Offline UI test: runs the app against a temporary database. python test_app.py"""
import json
import os
import tempfile

os.environ["EXTRACTOR_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("HIDE_HISTORY", None)

import extractor as ex  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

TRUTH = json.load(open("samples/truth.json"))


def run():
    return AppTest.from_file("app.py", default_timeout=60).run()


at = run()
assert not at.exception, at.exception
assert at.radio(key="nav").options == ["Extract", "History", "Usage & cost"], at.radio(key="nav").options
assert any("GEMINI_API_KEY" in e.value for e in at.error), "explains the missing key"

# History page, empty
at.radio(key="nav").set_value("History").run()
assert not at.exception and any("No invoices yet" in i.value for i in at.info)

ids = []
for name in ("invoice_01.png", "invoice_02.png", "invoice_03.png"):   # seed history like real extractions
    data = open(f"samples/{name}", "rb").read()
    ids.append(ex.save_invoice(name, data, "image/png", ex.Invoice.model_validate(TRUTH[name])))
at = run()
at.radio(key="nav").set_value("History").run()
assert not at.exception, at.exception
assert len(at.expander) == 3 and len(at.dataframe) == 3, "one entry + CSV preview per invoice"
newest = ids[-1]

at.button(key=f"edit-{newest}").click().run()
assert not at.exception, at.exception
at.button(key=f"del-{newest}").click().run()
assert any("cannot be undone" in w.value for w in at.warning), "asks for confirmation"
at.button(key=f"yes-{newest}").click().run()
assert not at.exception and len(at.expander) == 2 and ex.count_invoices() == 2, "invoice deleted"

# Usage page
at.radio(key="nav").set_value("Usage & cost").run()
assert not at.exception and len(at.metric) == 4

# the tabs switch pages, and the My Desktop window is rendered on the Extract page
at.radio(key="nav").set_value("Extract").run()
assert not at.exception and at.radio(key="nav").value == "Extract"
assert any("pk-dt" in h.value for h in at.get("html")), "desktop window is rendered"

os.environ["HIDE_HISTORY"] = "1"
at = run()
assert at.radio(key="nav").options == ["Extract", "Usage & cost"], "history hidden on public demo"
print("ok: nav, empty state, per-invoice history, edit, delete, usage, extract page, hide switch")
