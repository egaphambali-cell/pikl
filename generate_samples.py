"""Generate 10 synthetic invoice images + ground truth (samples/truth.json).

The documents are fictional and synthetic. They exist so the accuracy benchmark can run
without anyone's real financial data. Replace/add your own scans + truth entries for a harder test.
"""
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path("samples")
OUT.mkdir(exist_ok=True)
random.seed(7)

VENDORS = ["Toko Sinar Jaya", "CV Mitra Abadi", "Kopi Senja", "PT Karya Digital Nusantara",
           "Warung Bu Rina", "Bengkel Maju Motor", "Apotek Sehat Sentosa", "Studio Foto Lensa",
           "UD Tani Makmur", "Nusa Print & Copy"]
ITEMS = [("Kertas A4 80gsm", 45000), ("Tinta Printer", 120000), ("Kopi Susu", 22000),
         ("Jasa Desain", 350000), ("Ganti Oli", 85000), ("Vitamin C", 38000),
         ("Cetak Foto 4R", 3000), ("Pupuk 5kg", 67000), ("Hosting 1 Bulan", 99000),
         ("Nasi Goreng", 28000), ("Teh Botol", 6000), ("Map Folder", 4500)]
MONTHS_ID = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
             "Agustus", "September", "Oktober", "November", "Desember"]


def rp(n: int, style: str) -> str:
    s = f"{n:,}".replace(",", ".")
    return f"Rp {s}" if style == "id" else f"IDR {n:,}"


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


truth = {}
for i in range(10):
    style = "id" if i % 3 else "en"          # mix of Indonesian and English layouts
    vendor = VENDORS[i]
    inv_no = f"INV-{2026}{random.randint(1000, 9999)}"
    month = random.randint(1, 12)
    day = random.randint(1, 28)
    date_iso = f"2026-{month:02d}-{day:02d}"
    date_txt = f"{day} {MONTHS_ID[month-1]} 2026" if style == "id" else f"{date_iso}"
    chosen = random.sample(ITEMS, random.randint(2, 4))
    rows = []
    for name, price in chosen:
        qty = random.randint(1, 5)
        rows.append({"description": name, "quantity": qty, "unit_price": price, "amount": qty * price})
    subtotal = sum(r["amount"] for r in rows)
    tax = round(subtotal * 0.11)
    total = subtotal + tax

    img = Image.new("RGB", (800, 700 + 40 * len(rows)), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 30), vendor, fill="black", font=font(34))
    d.text((40, 85), "FAKTUR PENJUALAN" if style == "id" else "INVOICE", fill="black", font=font(24))
    d.text((40, 130), f"{'No. Faktur' if style == 'id' else 'Invoice No'}: {inv_no}", fill="black", font=font(22))
    d.text((40, 165), f"{'Tanggal' if style == 'id' else 'Date'}: {date_txt}", fill="black", font=font(22))
    y = 230
    d.text((40, y), "Item", fill="black", font=font(20))
    d.text((360, y), "Qty", fill="black", font=font(20))
    d.text((440, y), "Harga", fill="black", font=font(20))
    d.text((620, y), "Jumlah", fill="black", font=font(20))
    d.line((40, y + 30, 760, y + 30), fill="black", width=2)
    y += 50
    for r in rows:
        d.text((40, y), r["description"], fill="black", font=font(20))
        d.text((370, y), str(r["quantity"]), fill="black", font=font(20))
        d.text((440, y), rp(r["unit_price"], style), fill="black", font=font(20))
        d.text((620, y), rp(r["amount"], style), fill="black", font=font(20))
        y += 40
    d.line((40, y, 760, y), fill="black", width=2)
    y += 20
    for label, val in (("Subtotal", subtotal), ("PPN 11%" if style == "id" else "VAT 11%", tax), ("TOTAL", total)):
        d.text((440, y), label, fill="black", font=font(22))
        d.text((600, y), rp(val, style), fill="black", font=font(22))
        y += 40
    fname = f"invoice_{i+1:02d}.png"
    img.save(OUT / fname)
    truth[fname] = {"vendor_name": vendor, "invoice_number": inv_no, "date": date_iso, "currency": "IDR",
                    "subtotal": subtotal, "tax": tax, "total": total, "items": rows}

(OUT / "truth.json").write_text(json.dumps(truth, indent=2, ensure_ascii=False))
print(f"Wrote {len(truth)} sample invoices to {OUT}/")
