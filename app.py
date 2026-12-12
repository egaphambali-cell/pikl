"""pikl: upload invoices/receipts -> validated JSON/CSV -> history you can edit.
Theme: Y2K / Windows-98 desktop (grey bevelled windows, navy title bars, pixel icons).

The API key lives on the server (.env locally, Secrets on Streamlit Cloud), never in the UI.
"""
import base64
import datetime
import html
import os
import random
import tempfile

import pandas as pd
import streamlit as st

from extractor import (Invoice, check_consistency, count_invoices, delete_invoice, extract, get_preview,
                       list_invoices, save_invoice, send_webhook, stats, update_invoice)

PROVIDER = "gemini"
ASSETS = "assets"
HEADER = ["vendor_name", "invoice_number", "date", "currency", "subtotal", "tax", "total"]
ITEM_COLS = ["description", "quantity", "unit_price", "amount"]

SHOW_HISTORY = os.getenv("HIDE_HISTORY") != "1"
PAGES = ["Extract", "History", "Usage & cost"] if SHOW_HISTORY else ["Extract", "Usage & cost"]


# ------------------------------------------------------------------------------------------ assets
def _b64(path):
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode()


def load_logo():
    for ext, mime in (("png", "image/png"), ("svg", "image/svg+xml"), ("jpg", "image/jpeg"),
                      ("jpeg", "image/jpeg"), ("webp", "image/webp")):
        path = os.path.join(ASSETS, f"logo.{ext}")
        if os.path.exists(path):
            return f"data:{mime};base64,{_b64(path)}"
    return None


@st.cache_data(show_spinner=False)
def font_css():
    """Inter + Pixelify Sans (SIL OFL), embedded so the look never depends on a font server."""
    faces = []
    spec = [("Inter", f"inter-latin-{w}-normal.woff2", w) for w in (400, 500, 600, 700)] + \
           [("Pixelify Sans", f"pixelify-sans-latin-{w}-normal.woff2", w) for w in (400, 600, 700)]
    for family, file, weight in spec:
        path = os.path.join(ASSETS, "fonts", file)
        if os.path.exists(path):
            faces.append(f"@font-face{{font-family:'{family}';font-weight:{weight};font-style:normal;"
                         f"font-display:swap;src:url(data:font/woff2;base64,{_b64(path)}) format('woff2');}}")
    return "".join(faces)


SPRITES = {
    "doc": ["KKKKKKKK....", "KWWWWWWKK...", "KWWWWWWKWK..", "KWWWWWWKWWK.", "KWWWWWWKKKKK", "KWBBBBBBBBWK",
            "KWWWWWWWWWWK", "KWBBBBBBWWWK", "KWWWWWWWWWWK", "KWBBBBBBBBWK", "KWWWWWWWWWWK", "KWBBBBWRRRWK",
            "KWWWWWWWWWWK", "KKKKKKKKKKKK"],
    "pc": ["..KKKKKKKKKK..", ".KGGGGGGGGGGK.", ".KGKKKKKKKKGK.", ".KGKBBBBBBKGK.", ".KGKBWWBBBKGK.",
           ".KGKBWBBBBKGK.", ".KGKBBBBBBKGK.", ".KGKKKKKKKKGK.", ".KGGGGGGDDGGK.", ".KKKKKKKKKKKK.",
           "....KGGGGK....", "..KKKKKKKKKK..", ".KGGGGGGGGGGK.", ".KKKKKKKKKKKK."],
    "sheet": ["KKKKKKKKKKKK", "KBBBKBBBKBBK", "KKKKKKKKKKKK", "KWWWKWWWKWWK", "KKKKKKKKKKKK", "KWWWKWWWKWWK",
              "KKKKKKKKKKKK", "KWWWKWWWKWWK", "KKKKKKKKKKKK", "KWWWKWWWKWWK", "KKKKKKKKKKKK"],
    "arrow": ["K....", "KK...", "KKK..", "KKKK.", "KKKKK", "KKKK.", "KKK..", "KK...", "K...."],
    "folder": ["..KKKKK.......", ".KYYYYYK......", "KKKKKKKKKKKKKK", "KYYYYYYYYYYYYK", "KYWWWWWWWWWWYK", "KYYYYYYYYYYYYK",
               "KYYYYYYYYYYYYK", "KYYYYYYYYYYYYK", "KOOOOOOOOOOOOK", "KKKKKKKKKKKKKK"],
    "floppy": ["KKKKKKKKKKKKK.", "KSSTTTTTTSSSKK", "KSSTTTWTTSSSSK", "KSSTTTTTTSSSSK", "KSSSSSSSSSSSSK", "KSWWWWWWWWWWSK",
               "KSWWWWWWWWWWSK", "KSWBBBBBBBWWSK", "KSWWWWWWWWWWSK", "KSWBBBBBBWWWSK", "KSWWWWWWWWWWSK", "KSSSSSSSSSSSSK",
               "KKKKKKKKKKKKKK"],
    "heart": ["..KK...KK..", ".KHHK.KHHK.", "KHhHHKHHHHK", "KHhHHHHHHHK", "KHHHHHHHHHK", ".KHHHHHHHK.", "..KHHHHHK..",
              "...KHHHK...", "....KHK....", ".....K....."],
    "trash": ["....KKKK....", "KKKKKKKKKKKK", "KwwwwwwwwwwK", "KKKKKKKKKKKK", ".KTwKTwKTwK.", ".KTwKTwKTwK.", ".KTwKTwKTwK.",
              ".KTwKTwKTwK.", ".KTwKTwKTwK.", ".KTwKTwKTwK.", ".KKKKKKKKKK."],
    "warn": [".....KKKK.....", "....KYYYYK....", "....KYKKYK....", "...KYYKKYYK...", "...KYYKKYYK...", "..KYYYKKYYYK..",
             "..KYYYKKYYYK..", ".KYYYYYYYYYYK.", ".KYYYYKKYYYYK.", "KYYYYYKKYYYYYK", "KKKKKKKKKKKKKK"],
}
PALETTE = {"K": "#111111", "W": "#ffffff", "G": "#c0c0c0", "D": "#808080", "B": "#2f4fb5", "R": "#e02020", "Y": "#f2c230",
           "O": "#c8921a", "S": "#2f4fb5", "T": "#8a8a8a", "w": "#d4d4d4", "H": "#d33a3a", "h": "#f07a7a"}


def _sprite(name, x, y, cell):
    rows = SPRITES[name]
    rects = [f'<rect x="{x + c * cell}" y="{y + r * cell}" width="{cell}" height="{cell}" fill="{PALETTE[ch]}"/>'
             for r, row in enumerate(rows) for c, ch in enumerate(row) if ch in PALETTE]
    return "".join(rects), len(rows[0]) * cell, len(rows) * cell


def _svg(name, cell=4):
    """Pixel sprite as an <img> data-URI (inline <svg> is stripped by st.html's sanitizer)."""
    spr, w, h = _sprite(name, 0, 0, cell)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f'shape-rendering="crispEdges">{spr}</svg>')
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return f'<img src="{uri}" width="{w}" height="{h}" alt="" draggable="false" style="image-rendering:pixelated;display:block">'


DESKTOP_JS = """
(function () {
  var dt = document.getElementById('pk-dt');
  if (!dt || dt.dataset.ready) return;
  dt.dataset.ready = '1';
  var KEY = 'pikl-desktop-v2', saved = {}, z = 20;
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  function persist() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} }
  var items = Array.prototype.slice.call(dt.querySelectorAll('.dw'));
  var pos = {}, snap = false;
  function apply(el) {
    var p = pos[el.dataset.id], W = dt.clientWidth - el.offsetWidth, H = dt.clientHeight - el.offsetHeight;
    el.style.left = Math.max(0, Math.min(W, p.fx * W)) + 'px';
    el.style.top = Math.max(0, Math.min(H, p.y)) + 'px';
  }
  items.forEach(function (el) {
    var id = el.dataset.id, s = saved[id];
    pos[id] = s && typeof s.fx === 'number' ? {fx: s.fx, y: s.y} : {fx: parseFloat(el.dataset.fx), y: parseFloat(el.dataset.y)};
    if (s && s.gone) el.classList.add('gone');
  });
  function layout() { items.forEach(apply); }
  layout(); requestAnimationFrame(layout);
  if (window.ResizeObserver) new ResizeObserver(layout).observe(dt);
  var trash = dt.querySelector('[data-id="trash"]');
  function syncTrash() { trash.classList.toggle('full', items.some(function (e) { return e.classList.contains('gone'); })); }
  syncTrash();

  /* dragging */
  items.forEach(function (el) {
    el.addEventListener('pointerdown', function (ev) {
      if (ev.button > 0 || ev.target.closest('.nodrag')) return;
      var r = el.getBoundingClientRect(), ox = ev.clientX - r.left, oy = ev.clientY - r.top;
      el.style.zIndex = ++z; el.classList.add('drag');
      dt.querySelectorAll('.sel').forEach(function (n) { n.classList.remove('sel'); });
      el.classList.add('sel');
      try { el.setPointerCapture(ev.pointerId); } catch (e) {}
      function move(e) {
        var d = dt.getBoundingClientRect(), W = dt.clientWidth - el.offsetWidth, H = dt.clientHeight - el.offsetHeight;
        var x = e.clientX - d.left - ox, y = e.clientY - d.top - oy;
        if (snap) { x = Math.round(x / 16) * 16; y = Math.round(y / 16) * 16; }
        x = Math.max(0, Math.min(W, x)); y = Math.max(0, Math.min(H, y));
        el.style.left = x + 'px'; el.style.top = y + 'px';
        pos[el.dataset.id] = {fx: W > 0 ? x / W : 0, y: y};
        if (trash && el !== trash) {
          var a = el.getBoundingClientRect(), b = trash.getBoundingClientRect();
          trash.classList.toggle('hot', !(a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom));
        }
      }
      function up() {
        el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up);
        el.classList.remove('drag');
        var id = el.dataset.id;
        saved[id] = {fx: pos[id].fx, y: pos[id].y, gone: false};
        if (trash && el !== trash && trash.classList.contains('hot')) { el.classList.add('gone'); saved[id].gone = true; }
        if (trash) trash.classList.remove('hot');
        syncTrash(); persist();
      }
      el.addEventListener('pointermove', move); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
    });
  });
  dt.addEventListener('pointerdown', function (ev) { if (ev.target === dt) dt.querySelectorAll('.sel').forEach(function (n) { n.classList.remove('sel'); }); });

  /* reset layout */
  var reset = document.getElementById('dt-reset');
  if (reset) reset.addEventListener('click', function () {
    saved = {}; persist();
    items.forEach(function (el) {
      el.classList.remove('gone'); pos[el.dataset.id] = {fx: parseFloat(el.dataset.fx), y: parseFloat(el.dataset.y)}; apply(el);
    });
    syncTrash();
  });

  /* notice dialog */
  var msg = dt.querySelector('#nt-msg');
  dt.querySelector('#nt-yes').addEventListener('click', function () { msg.textContent = 'Great! Drop an invoice into the box below.'; });
  dt.querySelector('#nt-no').addEventListener('click', function () {
    msg.textContent = 'Okay, take your time.';
    var w = dt.querySelector('[data-id="notice"]'); w.classList.remove('shake'); void w.offsetWidth; w.classList.add('shake');
  });

  /* File menu: jumps between the real pages */
  var dd = dt.querySelector('#mn-dd');
  dt.querySelector('#mn-file').addEventListener('click', function (ev) { ev.stopPropagation(); dd.classList.toggle('open'); });
  document.addEventListener('click', function () { if (dd) dd.classList.remove('open'); });
  dd.addEventListener('click', function (ev) {
    var go = ev.target.closest('[data-go]'); if (!go) return;
    var name = go.dataset.go;
    Array.prototype.slice.call(document.querySelectorAll('.st-key-nav label')).some(function (l) {
      if (l.textContent.trim() === name) { l.click(); return true; } return false;
    });
  });

  /* options */
  var night = dt.querySelector('#op-night'), grid = dt.querySelector('#op-snap');
  night.addEventListener('click', function () { night.classList.toggle('on'); dt.classList.toggle('night', night.classList.contains('on')); });
  grid.addEventListener('click', function () { grid.classList.toggle('on'); snap = grid.classList.contains('on'); });

  /* heart */
  var heart = dt.querySelector('#ht'), cnt = dt.querySelector('#ht-n'), n = 0;
  heart.addEventListener('click', function () {
    n += 1; cnt.textContent = 'x' + n; heart.classList.remove('beat'); void heart.offsetWidth; heart.classList.add('beat');
  });

  /* progress bar loop */
  var bar = dt.querySelector('#pg-bar'), pct = dt.querySelector('#pg-pct'), lab = dt.querySelector('#pg-lab'), v = 0, hold = 0;
  var timer = setInterval(function () {
    if (!document.body.contains(dt)) { clearInterval(timer); return; }
    if (v >= 100) { if (++hold > 10) { v = 0; hold = 0; lab.textContent = 'Reading invoice...'; } }
    else { v = Math.min(100, v + 2 + Math.floor(Math.random() * 4)); if (v >= 100) lab.textContent = 'Done! 1 invoice read'; }
    bar.style.width = v + '%'; pct.textContent = v + '%';
  }, 140);
})();
"""


@st.cache_data(show_spinner=False)
def desktop_html():
    """The 'My Desktop' window: draggable pixel icons and mini-windows (drag, snap, trash, menu, toggles)."""
    def icon(id_, spr, label, fx, y, cls=""):
        return (f'<div class="dw ico {cls}" data-id="{id_}" data-fx="{fx}" data-y="{y}">{_svg(spr)}<span class="lbl">{label}</span></div>')

    def win(id_, title, body, fx, y, w, cls=""):
        return (f'<div class="dw pxw {cls}" data-id="{id_}" data-fx="{fx}" data-y="{y}" style="width:{w}px">'
                f'<div class="pxt"><span>{title}</span><span class="pxc"><i>_</i><i>&#9633;</i><i>&#215;</i></span></div>'
                f'<div class="pxb">{body}</div></div>')

    notice = win("notice", "Notice",
                 f'<div class="nt"><div class="nt-i">{_svg("warn", 3)}</div><div id="nt-msg">Ready to read an invoice?</div></div>'
                 '<div class="nt-btns nodrag"><button id="nt-yes" class="pxbtn">Yes</button><button id="nt-no" class="pxbtn">No</button></div>',
                 0.01, 14, 250)
    menu = win("menu", "pikl.menu",
               '<div class="mbar nodrag"><span id="mn-file">File</span><span>Edit</span><span>View</span><span>Help</span></div>'
               '<div id="mn-dd" class="dd nodrag"><div data-go="Extract"><b>New</b><i>Ctrl+N</i></div>'
               '<div data-go="History"><b>Open...</b><i>Ctrl+O</i></div><div data-go="Usage &amp; cost"><b>Properties</b><i>Ctrl+P</i></div>'
               '<hr><div><b>Exit</b></div></div><div class="mhint">Click File, then pick a page</div>',
               0.72, 14, 205)
    progress = win("progress", "Working...",
                   '<div id="pg-lab" class="pg-lab">Reading invoice...</div>'
                   '<div class="pg"><i id="pg-bar"></i></div><div class="pg-row"><span>gemini</span><b id="pg-pct">0%</b></div>',
                   0.01, 176, 250)
    options = win("options", "Options",
                  '<div class="op nodrag" id="op-snap"><span class="cb"></span>Snap to grid</div>'
                  '<div class="op nodrag" id="op-night"><span class="tg"></span>Night desktop</div>',
                  0.68, 184, 190)
    tip = '<div class="dw tipb" data-id="tip" data-fx="0.99" data-y="200">Drag me around! Drop things on the trash.</div>'
    heart = (f'<div class="dw ico" data-id="heart" data-fx="0.50" data-y="186"><div id="ht" class="ht">{_svg("heart")}</div>'
             '<span class="lbl">i <span id="ht-n">love</span> u</span></div>')
    parts = [
        notice,
        icon("pdf", "doc", "invoice.pdf", 0.31, 16),
        icon("exe", "pc", "pikl.exe", 0.41, 16),
        icon("csv", "sheet", "data.csv", 0.51, 22),
        menu,
        icon("trash", "trash", "Trash", 0.97, 20, "trash"),
        progress,
        icon("folder", "folder", "invoices", 0.30, 190),
        icon("floppy", "floppy", "save.dsk", 0.40, 188),
        heart, options, tip,
    ]
    return ('<div class="pk-hero"><div class="tb"><span>My Desktop</span>'
            '<span class="ctl"><b id="dt-reset" title="Reset layout">&#8634;</b> _ &#9633; &#215;</span></div>'
            f'<div class="dt" id="pk-dt">{"".join(parts)}</div></div>')


def e(x):
    return html.escape("" if x is None else str(x))


# ------------------------------------------------------------------------------------------ page + style
st.set_page_config(page_title="pikl", page_icon="🧾", layout="wide", initial_sidebar_state="collapsed")

st.markdown(f"<style>{font_css()}</style>", unsafe_allow_html=True)
st.markdown("""
<style>
/* TEMA: Y2K / WINDOWS-98 DESKTOP. Grey bevelled windows, navy title bars, sunken white fields, pixel icons. */
:root {
  --g: #d6d4cf; --g2: #e7e5e0; --dk: #8f8d88; --dk2: #3a3935; --navy: #2f4fb5; --navy2: #2f4fb5; --ink: #111111; --page: #e9e7e2; --red: #d33a3a;
  --ui: 'Inter', Tahoma, 'Segoe UI', sans-serif; --px: 'Pixelify Sans', 'Courier New', monospace;
  --raised: inset -1px -1px #808080, inset 1px 1px #dfdfdf;
  --sunken: inset 1px 1px #404040, inset -1px -1px #dfdfdf;
}
[data-testid="stSidebar"], [data-testid="collapsedControl"], [data-testid="stSidebarCollapsedControl"],
[data-testid="stHeader"], [data-testid="stToolbar"], #MainMenu, footer {display:none !important;}
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] style) {display:none;}
html, body, .stApp, [data-testid="stMain"], [data-testid="stAppViewContainer"] {background-color: var(--page) !important; color: var(--ink);}
.stApp {background-image: linear-gradient(rgba(47,79,181,.07) 1px, transparent 1px), linear-gradient(90deg, rgba(47,79,181,.07) 1px, transparent 1px) !important; background-size: 16px 16px !important;}
[data-testid="stAppViewContainer"], [data-testid="stMain"] {background: transparent !important;}
::selection {background: var(--navy); color: #fff;}
.stApp :is(p, span:not([data-testid="stIconMaterial"]):not([translate="no"]), div, label, li, td, th, summary, a, input, textarea, button, h1, h2, h3) {
  font-family: var(--ui) !important;}
#root .stApp :is(.pk-title, .pk-label, .pk-stamp, .pk-meta, .pk-subhead, .tb, .how-it-works b, [data-testid="stMetricValue"], [data-testid="stMetricValue"] *,
  [data-testid="stMetricLabel"] p, .st-key-nav label p, [data-testid^="stBaseButton"] p, [data-testid="stExpander"] summary p) {font-family: var(--px) !important;}

/* page */
[data-testid="stMainBlockContainer"] {max-width: none !important; width: 100% !important; margin: 0 !important; padding: 0 2rem 4rem !important;}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"], [data-testid="stMainBlockContainer"] > div > [data-testid="stVerticalBlock"] {gap: 1.6rem !important;}

/* taskbar: logo | tabs | clock */
[data-testid="stLayoutWrapper"]:has(> .st-key-topbar) {position: sticky; top: 0; z-index: 1000; margin: 0 -2rem; width: calc(100% + 4rem) !important; max-width: none !important; flex: none;
  background: #ffffff; border-bottom: 2px solid var(--ink); box-shadow: 0 3px 0 rgba(0,0,0,.12);}
.st-key-topbar {background: transparent; border: none; box-shadow: none; padding: .45rem 2rem .55rem !important; margin: 0 !important;}
.st-key-topbar [data-testid="stVerticalBlock"] {gap: 0 !important;}
.pk-logo {font-family: var(--px); font-weight: 700; font-size: 2.4rem; line-height: 1;}
img.pk-logo-img {height: 46px; width: auto; max-width: 100%; object-fit: contain; object-position: left center; display: block; transition: transform .15s;}
img.pk-logo-img:hover {transform: translateY(-2px);}
.pk-meta {margin-left: auto; width: fit-content; text-align: right; font-size: .78rem; line-height: 1.3;}
.pk-meta b {font-weight: 600;}

/* tabs: toggle buttons, the active one is pressed in and dithered */
.st-key-nav {display: flex; justify-content: center; width: 100%;}
.st-key-nav div[data-testid="stRadio"] {display: flex !important; justify-content: center !important; width: 100% !important;}
.st-key-nav [role="radiogroup"] {display: inline-flex !important; gap: 3px !important; flex-wrap: nowrap; background: var(--g); padding: 5px; border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; box-shadow: var(--raised), 3px 3px 0 rgba(0,0,0,.2);}
.st-key-nav [role="radiogroup"] > div {margin: 0 !important;}
.st-key-nav label[data-testid="stRadioOption"] {margin: 0 !important; padding: .32rem 1.9rem !important; cursor: pointer; background: var(--g); display: flex; align-items: center;
  border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; box-shadow: var(--raised);}
.st-key-nav label[data-testid="stRadioOption"] > div > div:first-child {display: none !important;}
.st-key-nav label[data-testid="stRadioOption"] p {font-size: .9rem !important; margin: 0 !important; color: var(--ink) !important; white-space: nowrap;}
.st-key-nav label[data-testid="stRadioOption"]:hover {background: var(--g2);}
.st-key-nav label[data-testid="stRadioOption"][data-selected="true"] {border-color: var(--dk2) #fff #fff var(--dk2); box-shadow: inset 1px 1px var(--dk), inset -1px -1px var(--g2);
  background: conic-gradient(#fff 25%, var(--g) 0 50%, #fff 0 75%, var(--g) 0) 0 0 / 2px 2px;}
.st-key-nav label[data-testid="stRadioOption"][data-selected="true"] p {font-weight: 700;}

/* windows: title bar + raised frame */
.pk-hero, [class*="st-key-card_"] {background: var(--g) !important; border: 2px solid !important; border-color: #fff var(--dk2) var(--dk2) #fff !important; border-radius: 0 !important;
  box-shadow: var(--raised), 4px 4px 0 rgba(0,0,0,.28) !important; position: relative;}
.tb, [class*="st-key-card_"]::before {display: flex; align-items: center; justify-content: space-between; background: var(--navy);
  color: #fff; font-family: var(--px); font-weight: 600; font-size: .85rem; letter-spacing: .02em; height: 24px; padding: 0 .35rem 0 .5rem;}
.tb .ctl {background: var(--g); color: var(--ink); border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; font-size: .7rem; padding: 0 .35rem; line-height: 1.1; letter-spacing: .12em;}
.pk-hero {padding: 3px;}
.dt {position: relative; height: 330px; margin-top: 3px; overflow: hidden; border: 2px solid; border-color: var(--dk) #fff #fff var(--dk); box-shadow: inset 1px 1px var(--dk2);
  background-color: #f6f5f1; background-image: linear-gradient(rgba(47,79,181,.10) 1px, transparent 1px), linear-gradient(90deg, rgba(47,79,181,.10) 1px, transparent 1px);
  background-size: 16px 16px; transition: background-color .25s;}
.dt.night {background-color: #1b2035; background-image: linear-gradient(rgba(255,255,255,.07) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.07) 1px, transparent 1px);}
.dt.night .lbl {color: #fff;}
.dw {position: absolute; left: 0; top: 0; touch-action: none; user-select: none; -webkit-user-select: none; cursor: grab; transition: transform .15s, opacity .2s;}
.dw.drag {cursor: grabbing; transform: translate(-2px,-3px); filter: drop-shadow(5px 6px 0 rgba(0,0,0,.28)); transition: none;}
.dw.gone {display: none;}
.dw .nodrag {cursor: default;}
.ico {display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 4px; min-width: 70px;}
.ico img {display: block; transition: transform .12s; pointer-events: none;}
.ico:hover img {transform: translateY(-3px);}
.lbl {font-family: var(--px) !important; font-size: .8rem; line-height: 1.1; padding: 1px 5px; color: #111; text-align: center; white-space: nowrap;}
.ico.sel .lbl {background: var(--navy); color: #fff;}
.ico.trash.hot img {transform: scale(1.18) rotate(-6deg);}
.ico.trash.full .lbl::after {content: " (full)";}
.ht.beat {animation: beat .35s ease;}
@keyframes beat {0% {transform: scale(1);} 40% {transform: scale(1.4);} 100% {transform: scale(1);}}
#root .stApp :is(.lbl, .pxt, .pxt span, .pxbtn, .mbar span, .dd div, .dd div b, .dd div i, .pg-lab, .pg-row, .pg-row b, .op, .mhint) {font-family: var(--px) !important;}
/* mini windows in the newer pixel-UI style: black pixel outline, notched corners, flat blue title bar */
.pxw {background: var(--g2); box-shadow: 0 -2px 0 #111, 0 2px 0 #111, -2px 0 0 #111, 2px 0 0 #111, 5px 6px 0 rgba(0,0,0,.2), inset 2px 2px #fff, inset -2px -2px #bdbbb6;}
.pxt {display: flex; justify-content: space-between; align-items: center; background: var(--navy); color: #fff; font-family: var(--px) !important; font-size: .9rem; padding: 2px 4px 2px 8px; margin: 2px 2px 0;}
.pxc {display: flex; gap: 3px;}
.pxc i {font-style: normal; background: var(--g); color: #111; width: 16px; height: 16px; line-height: 14px; text-align: center; font-size: .65rem; box-shadow: 0 0 0 1px #111;}
.pxb {padding: .6rem .7rem .7rem; font-size: .78rem; position: relative;}
.nt {display: flex; align-items: center; gap: .7rem; margin-bottom: .6rem;}
.nt-i {flex: none;}
.nt-btns {display: flex; gap: .5rem; justify-content: center;}
.pxbtn {font-family: var(--px) !important; font-size: .85rem; min-width: 64px; padding: 2px 10px; background: var(--g); color: #111; border: none; cursor: pointer;
  box-shadow: 0 0 0 2px #111, inset 2px 2px #fff, inset -2px -2px #9b9994;}
.pxbtn:hover {background: var(--g2);}
.pxbtn:active {box-shadow: 0 0 0 2px #111, inset 2px 2px #9b9994, inset -2px -2px #fff;}
.shake {animation: shake .35s;}
@keyframes shake {20% {transform: translateX(-5px);} 40% {transform: translateX(5px);} 60% {transform: translateX(-3px);} 80% {transform: translateX(3px);}}
.mbar {display: flex; gap: .2rem; margin: -.2rem -.3rem .3rem; border-bottom: 2px solid #111; padding-bottom: 2px;}
.mbar span {padding: 1px .55rem; font-family: var(--px) !important; font-size: .85rem; cursor: pointer;}
.mbar span:hover, #mn-file:active {background: var(--navy); color: #fff;}
.dd {display: none; position: absolute; left: .4rem; top: 2rem; width: 175px; background: var(--g2); z-index: 60; box-shadow: 0 0 0 2px #111, 4px 4px 0 rgba(0,0,0,.25);}
.dd.open {display: block;}
.dd div {display: flex; justify-content: space-between; padding: 3px .6rem; font-family: var(--px) !important; font-size: .85rem; cursor: pointer;}
.dd div b {font-weight: 400;}
.dd div i {font-style: normal; opacity: .6; font-size: .72rem;}
.dd div:hover {background: var(--navy); color: #fff;}
.dd hr {border: none; border-top: 2px solid #111; margin: 3px 0;}
.mhint {font-size: .68rem; opacity: .7; padding-top: .2rem;}
.pg-lab {font-family: var(--px) !important; font-size: .85rem; margin-bottom: .4rem;}
.pg {height: 18px; background: #fff; box-shadow: 0 0 0 2px #111; padding: 2px;}
.pg i {display: block; height: 100%; width: 0; background: repeating-linear-gradient(90deg, var(--navy) 0 10px, transparent 10px 12px); transition: width .14s linear;}
.pg-row {display: flex; justify-content: space-between; font-family: var(--px) !important; font-size: .75rem; margin-top: .4rem;}
.op {display: flex; align-items: center; gap: .55rem; padding: 3px 0; font-family: var(--px) !important; font-size: .85rem; cursor: pointer;}
.cb {width: 16px; height: 16px; background: #fff; box-shadow: 0 0 0 2px #111; position: relative; flex: none;}
.op.on .cb::after {content: ""; position: absolute; left: 4px; top: 0; width: 5px; height: 10px; border: solid #111; border-width: 0 3px 3px 0; transform: rotate(40deg);}
.tg {width: 34px; height: 18px; background: #a9a7a2; box-shadow: 0 0 0 2px #111; position: relative; flex: none; transition: background .15s;}
.tg::after {content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; background: #fff; box-shadow: 0 0 0 1px #111; transition: left .15s;}
.op.on .tg {background: #2fb35a;}
.op.on .tg::after {left: 18px;}
.tipb {background: #fbe9a6; color: #111; padding: .5rem .7rem; font-size: .74rem; line-height: 1.3; width: 150px; box-shadow: 0 0 0 2px #111, 4px 4px 0 rgba(0,0,0,.2);}
.tipb::after {content: ""; position: absolute; left: 18px; bottom: -10px; width: 10px; height: 10px; background: #fbe9a6; box-shadow: 2px 0 0 #111, 0 2px 0 #111; transform: rotate(0);}

[class*="st-key-card_"] {padding: 3px .9rem 1rem !important; height: 100%; box-sizing: border-box;}
[class*="st-key-card_"]::before {margin: -3px -.9rem 0 !important; align-self: stretch; content: "pikl.exe";}
[class*="st-key-card_"]::after {content: "_ □ ×"; position: absolute; top: 4px; right: 6px; background: var(--g); color: var(--ink); border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff;
  font-family: var(--px); font-size: .7rem; padding: 0 .35rem; line-height: 1.1; letter-spacing: .12em;}
.st-key-card_1::before {content: "Extract.exe";}
.st-key-card_2::before {content: "Open - invoices";}
.st-key-card_3::before {content: "Help Topics: pikl Help";}
.st-key-card_4::before {content: "History.log";}
.st-key-card_5::before {content: "Usage.sys";}
[class*="st-key-card_"] [data-testid="stVerticalBlock"] {padding: 0 !important; gap: 1rem !important; border: none !important; box-shadow: none !important; background: transparent !important;}
[class*="st-key-card_"] {gap: .9rem !important;}

/* type */
.pk-title {font-weight: 700 !important; font-size: 1.55rem !important; line-height: 1.1; margin: 0 0 .5rem 0 !important; padding: 0 !important;}
.pk-title::after {content: ""; display: block; border-top: 1px solid var(--dk); border-bottom: 1px solid #fff; margin-top: .6rem;}
.pk-sub {font-size: .82rem !important; line-height: 1.55; margin: 0 0 .9rem 0 !important;}
.pk-label {display: inline-block; background: var(--navy); color: #fff !important; padding: .1rem .6rem !important; margin: 0 0 .7rem 0 !important; font-weight: 600; font-size: .85rem !important; line-height: 1.4;}
.pk-subhead {font-weight: 600 !important; font-size: .85rem !important; margin: .6rem 0 .5rem 0 !important; padding-bottom: .35rem; border-bottom: 1px solid var(--dk); box-shadow: 0 1px #fff;}
.pk-row {display: flex; align-items: center; gap: .8rem; margin-top: .4rem;}
.pk-row .pk-label {margin: 0 !important;}
.pk-stamp {display: inline-block; background: var(--g); border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; box-shadow: var(--raised); padding: .1rem .6rem; font-size: .8rem; animation: pop .3s ease both;}
@keyframes pop {from {transform: translateY(-6px); opacity: 0;} to {transform: none; opacity: 1;}}

.how-it-works {font-size: .8rem; line-height: 1.5; margin: 0; padding: 0; list-style: none;}
.how-it-works li {display: flex; align-items: center; gap: .6rem; margin-bottom: .5rem; padding-bottom: .5rem; border-bottom: 1px solid var(--dk); box-shadow: 0 1px #fff; transition: padding-left .12s;}
.how-it-works li:last-child {border-bottom: none; box-shadow: none; margin-bottom: 0; padding-bottom: 0;}
.how-it-works li:hover {padding-left: .4rem;}
.how-it-works b {display: inline-flex; align-items: center; justify-content: center; width: 1.4rem; height: 1.4rem; background: var(--g); border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; font-size: .8rem;}
.pk-note {font-size: .68rem; color: #333; line-height: 1.5; margin-top: .6rem !important;}

/* buttons: raised, they sink when pressed; the main one gets the extra black outline like a default button */
[data-testid^="stBaseButton"] {min-height: 2.2rem; padding: .2rem 1.2rem; border-radius: 0 !important; background: var(--g) !important; border: 2px solid !important;
  border-color: #fff var(--dk2) var(--dk2) #fff !important; box-shadow: var(--raised) !important; color: var(--ink) !important;}
[data-testid^="stBaseButton"] p {font-weight: 600; font-size: .9rem !important; margin: 0 !important; color: var(--ink) !important;}
[data-testid^="stBaseButton"]:hover:not(:disabled) {background: var(--g2) !important;}
[data-testid^="stBaseButton"]:active:not(:disabled) {border-color: var(--dk2) #fff #fff var(--dk2) !important; box-shadow: inset 1px 1px var(--dk), inset -1px -1px var(--g2) !important; transform: translate(1px,1px);}
[data-testid^="stBaseButton-primary"] {background: var(--navy) !important; border-color: #7f9af0 #172a6b #172a6b #7f9af0 !important; box-shadow: inset -1px -1px #1f3a8c, inset 1px 1px #4a69cf !important; outline: 2px solid #111; outline-offset: 0;}
[data-testid^="stBaseButton-primary"] p {font-weight: 700; color: #fff !important;}
[data-testid^="stBaseButton-primary"]:hover:not(:disabled) {background: #3d5fc9 !important;}
[class*="st-key-del-"] button, [class*="st-key-yes-"] button {background: var(--red) !important; border-color: #f08a8a #7a1c1c #7a1c1c #f08a8a !important; box-shadow: inset -1px -1px #a32a2a, inset 1px 1px #e05a5a !important; outline: none;}
[class*="st-key-del-"] button p, [class*="st-key-yes-"] button p {color: #fff !important;}
[class*="st-key-del-"] button:hover:not(:disabled), [class*="st-key-yes-"] button:hover:not(:disabled) {background: #e24d4d !important;}
[data-testid^="stBaseButton"]:disabled {opacity: 1; }
[data-testid^="stBaseButton"]:disabled p {color: var(--dk) !important; text-shadow: 1px 1px #fff;}

/* sunken fields: uploader, json, tables, metrics */
[data-testid="stFileUploaderDropzone"] {background: #fff !important; border: 2px solid !important; border-color: var(--dk) #fff #fff var(--dk) !important; box-shadow: inset 1px 1px var(--dk2); border-radius: 0 !important; padding: 1.3rem !important; transition: background .12s;}
[data-testid="stFileUploaderDropzone"]:hover {background: conic-gradient(#fff 25%, var(--g2) 0 50%, #fff 0 75%, var(--g2) 0) 0 0 / 4px 4px !important;}
[data-testid="stFileUploaderDropzone"] small, [data-testid="stFileUploaderDropzone"] span {font-size: .72rem !important; color: var(--ink);}
[data-testid="stFileUploaderFile"] {border-radius: 0; background: #fff; border: 2px solid; border-color: var(--dk) #fff #fff var(--dk); padding: .4rem !important; animation: pop .25s ease both;}
[data-testid="stDataFrame"], [data-testid="stJson"] {border: 2px solid; border-color: var(--dk) #fff #fff var(--dk); box-shadow: inset 1px 1px var(--dk2); border-radius: 0; overflow: hidden; background: #fff !important;}
[data-testid="stMetric"] {background: #fff; border: 2px solid; border-color: var(--dk) #fff #fff var(--dk); box-shadow: inset 1px 1px var(--dk2), 3px 3px 0 rgba(0,0,0,.2); padding: .9rem 1rem; transition: background .1s;}
[data-testid="stMetric"]:hover {background: var(--navy);}
[data-testid="stMetric"]:hover * {color: #fff !important;}
[data-testid="stMetricLabel"] p {font-size: .85rem !important; font-weight: 600;}
[data-testid="stMetricValue"] {font-size: 1.8rem !important; font-weight: 700;}

/* expanders = collapsible windows; hover highlights like a selected menu item */
[data-testid="stExpander"] details {border: 2px solid !important; border-color: #fff var(--dk2) var(--dk2) #fff !important; border-radius: 0 !important; background: var(--g) !important; box-shadow: var(--raised); margin-bottom: .4rem;}
[data-testid="stExpander"] summary {padding: .5rem .8rem;}
[data-testid="stExpander"] summary p {font-size: .9rem !important; font-weight: 600;}
[data-testid="stExpander"] summary:hover {background: var(--navy) !important;}
[data-testid="stExpander"] summary:hover * {color: #fff !important;}
[data-testid="stExpanderDetails"] {background: #fff; margin: 0 .4rem .4rem; padding: .8rem !important; border: 2px solid; border-color: var(--dk) #fff #fff var(--dk); box-shadow: inset 1px 1px var(--dk2);}

/* message boxes, status, toast */
[data-testid="stAlert"] {border-radius: 0 !important; background: var(--g) !important; border: 2px solid !important; border-color: #fff var(--dk2) var(--dk2) #fff !important; box-shadow: var(--raised), 3px 3px 0 rgba(0,0,0,.25);}
[data-testid="stAlert"] > div {background: transparent !important;}
[data-testid="stAlert"] p {font-size: .8rem !important; font-weight: 500; color: var(--ink) !important;}
[data-testid="stStatus"], [data-testid="stStatus"] details {border-radius: 0 !important; background: var(--g) !important; border: 2px solid !important; border-color: #fff var(--dk2) var(--dk2) #fff !important;}
[data-testid="stToast"] {border-radius: 0 !important; background: var(--g) !important; border: 2px solid !important; border-color: #fff var(--dk2) var(--dk2) #fff !important; box-shadow: 4px 4px 0 rgba(0,0,0,.3) !important;}
input, textarea, [data-baseweb="select"] > div {border-radius: 0 !important;}
[data-testid="stCaptionContainer"] p {font-size: .72rem !important; color: #333;}

/* scrollbars, because why not */
::-webkit-scrollbar {width: 16px; height: 16px;}
::-webkit-scrollbar-track {background: conic-gradient(#fff 25%, var(--g) 0 50%, #fff 0 75%, var(--g) 0) 0 0 / 2px 2px;}
::-webkit-scrollbar-thumb {background: var(--g); border: 2px solid; border-color: #fff var(--dk2) var(--dk2) #fff; box-shadow: var(--raised);}
</style>
""", unsafe_allow_html=True)

ss = st.session_state
ss.setdefault("nav", "Extract")
ss.setdefault("results", [])
ss.setdefault("up_key", 0)
if ss.nav not in PAGES:
    ss.nav = "Extract"


def set_state(**kw):
    for k, v in kw.items():
        ss[k] = v


# ------------------------------------------------------------------------------------------ head bar
logo = load_logo()
brand = f'<img class="pk-logo-img" src="{logo}" alt="pikl">' if logo else '<div class="pk-logo">pikl.</div>'
today = datetime.datetime.now().strftime("%d.%m.%Y")

with st.container(key="topbar"):
    c_logo, c_nav, c_meta = st.columns([1.5, 3.0, 1.5], vertical_alignment="center")
    c_logo.markdown(brand, unsafe_allow_html=True)
    c_meta.markdown(f'<div class="pk-meta"><b>Invoice extractor</b><br>{today}</div>', unsafe_allow_html=True)
    page = c_nav.radio("Menu", PAGES, horizontal=True, key="nav", label_visibility="collapsed")

if not os.getenv("GEMINI_API_KEY"):
    st.error("GEMINI_API_KEY is not configured on the server. Add it to `.env` (local) or Secrets (Streamlit Cloud).")


def title(text, sub=None):
    st.markdown(f'<h1 class="pk-title">{e(text)}</h1>' + (f'<p class="pk-sub">{e(sub)}</p>' if sub else ""),
                unsafe_allow_html=True)


# ------------------------------------------------------------------------------------------ Extract
def page_extract():
    st.html(desktop_html() + f"<script>{DESKTOP_JS}</script>", unsafe_allow_javascript=True)

    with st.container(border=True, key="card_1"):
        title("Extract an invoice",
              "Upload an invoice or receipt. pikl reads it with AI and returns clean, validated data you can "
              "download as JSON or CSV.")
    
    left, right = st.columns([1, 1], gap="large")
    with left:
        with st.container(border=True, key="card_2"):
            st.markdown('<h2 class="pk-label">Choose your files</h2>', unsafe_allow_html=True)
            files = st.file_uploader("Invoices / receipts", type=["png", "jpg", "jpeg", "webp", "pdf"],
                                     accept_multiple_files=True, key=f"up-{ss.up_key}", label_visibility="collapsed")
    with right:
        with st.container(border=True, key="card_3"):
            st.markdown('<h2 class="pk-label">How it works</h2>', unsafe_allow_html=True)
            st.markdown('<ul class="how-it-works">'
                        '<li><b>1</b> Upload PNG, JPG or PDF</li>'
                        '<li><b>2</b> AI reads the document</li>'
                        '<li><b>3</b> Check, edit, download</li>'
                        '</ul>', unsafe_allow_html=True)
            st.markdown('<p class="pk-note">Files are sent to Google\'s Gemini API. Avoid sensitive documents.</p>', unsafe_allow_html=True)

    st.markdown('<div style="margin-top: 0.5rem;"></div>', unsafe_allow_html=True)
    _, mid, _ = st.columns([2, 1, 2])
    if files and mid.button("Extract", type="primary", width="stretch"):
        results = []
        for f in files:
            with st.status(f"Processing {f.name}…", expanded=False) as status:
                with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(f.name)[1]) as tmp:
                    tmp.write(f.getvalue())
                try:
                    res = extract(tmp.name, PROVIDER)
                except RuntimeError as err:
                    status.update(label=f"{f.name}: failed", state="error")
                    st.error(str(err))
                    continue
                finally:
                    os.unlink(tmp.name)
                status.update(label=f"{f.name}: done" + (" (from cache)" if res.cached else ""), state="complete")
            if SHOW_HISTORY:
                save_invoice(f.name, f.getvalue(), f.type or "", res.invoice)
            results.append({"name": f.name, "res": res})
        ss.results = results
        if results:
            st.toast(f"{len(results)} invoice(s) extracted", icon="✅")

    rows = []
    if ss.results:
        st.markdown(f'<div class="pk-row"><h2 class="pk-label">Results</h2><span class="pk-stamp">{len(ss.results)} extracted</span></div>',
                    unsafe_allow_html=True)
    for i, item in enumerate(ss.results):
        res, inv = item["res"], item["res"].invoice
        with st.expander(f"{item['name']} · {inv.vendor_name or 'unknown vendor'} · total {inv.total}", expanded=True):
            c1, c2 = st.columns(2, gap="medium")
            c1.json(inv.model_dump())
            if inv.items:
                c2.dataframe(pd.DataFrame([it.model_dump() for it in inv.items]), hide_index=True)
            for w in res.warnings:
                c2.warning(w)
            c2.caption("cache hit" if res.cached else
                       f"{res.latency_s:.1f}s · {res.attempts} attempt(s) · "
                       f"{res.input_tokens}+{res.output_tokens} tokens · ~${res.cost_usd:.5f}")
            webhook = os.getenv("WEBHOOK_URL")
            if webhook and c2.button("Send to webhook", key=f"wh-{i}"):
                c2.success(f"Webhook responded {send_webhook(webhook, inv, item['name'])}")
        rows.append({"filename": item["name"], **inv.model_dump(exclude={"items"}), "items": len(inv.items)})
    if rows:
        df = pd.DataFrame(rows)
        st.markdown('<h2 class="pk-label" style="margin-top:1.5rem !important;">All results</h2>', unsafe_allow_html=True)
        st.dataframe(df, hide_index=True)
        st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8-sig"), "invoices.csv", "text/csv")


# ------------------------------------------------------------------------------------------ History
def invoice_csv_df(name, inv):
    head = {"filename": name, **{k: getattr(inv, k) for k in HEADER}}
    rows = [head | {"item": it.description, "quantity": it.quantity, "unit_price": it.unit_price,
                    "amount": it.amount} for it in inv.items]
    return pd.DataFrame(rows or [head | {"item": None, "quantity": None, "unit_price": None, "amount": None}])


def clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return None if isinstance(v, str) and not v.strip() else v


def short_total(inv):
    if inv.total is None:
        return "no total"
    n = f"{inv.total:,.0f}" if float(inv.total).is_integer() else f"{inv.total:,.2f}"
    return f"{inv.currency} {n}" if inv.currency else n


def page_history():
    total_n = count_invoices()
    
    with st.container(border=True, key="card_4"):
        title("Invoice history", "Every invoice you extracted. Open one to see the original, preview its CSV, edit or delete it.")
        
    if total_n == 0:
        st.info("No invoices yet. Every invoice you extract will be listed here.")
        return
    limit = ss.setdefault("hist_limit", 20)
    st.caption(f"{total_n} invoice(s), newest first.")
    for rec in list_invoices(limit):
        iid, inv = rec["id"], rec["invoice"]
        label = f"{inv.vendor_name or rec['filename']} · {inv.date or 'no date'} · {short_total(inv)}"
        if rec["corrected"]:
            label += " · edited"
        with st.expander(label, expanded=ss.get("open_id") == iid):
            c_img, c_csv = st.columns([1, 1], gap="large")
            c_img.markdown('<h3 class="pk-subhead">Original document</h3>', unsafe_allow_html=True)
            img = get_preview(iid) if rec["has_preview"] else None
            if img:
                c_img.image(img, width="stretch")
            else:
                c_img.info("No image preview (PDF files are not previewed).")
            c_csv.markdown('<h3 class="pk-subhead">CSV preview</h3>', unsafe_allow_html=True)
            df_csv = invoice_csv_df(rec["filename"], inv)
            c_csv.dataframe(df_csv, hide_index=True)
            for w in check_consistency(inv):
                c_csv.warning(w)
            c_csv.download_button("Download CSV", df_csv.to_csv(index=False).encode("utf-8-sig"),
                                  f"{os.path.splitext(rec['filename'])[0]}.csv", "text/csv", key=f"csv-{iid}")

            b1, b2, _ = c_csv.columns([1, 1, 2], gap="small")
            b1.button("Edit", key=f"edit-{iid}", width="stretch",
                      on_click=set_state, kwargs={"editing": iid, "open_id": iid, "confirm_delete": None})
            b2.button("Delete", key=f"del-{iid}", width="stretch",
                      on_click=set_state, kwargs={"confirm_delete": iid, "open_id": iid, "editing": None})

            if ss.get("confirm_delete") == iid:
                st.warning("Delete this invoice and its image preview? This cannot be undone.")
                y, n, _ = st.columns([1, 1, 3], gap="small")
                if y.button("Yes, delete", key=f"yes-{iid}", type="primary"):
                    delete_invoice(iid)
                    set_state(confirm_delete=None, open_id=None, editing=None)
                    st.rerun()
                n.button("Cancel", key=f"no-{iid}", on_click=set_state, kwargs={"confirm_delete": None})

            if ss.get("editing") == iid:
                ver = int(rec["updated"] * 1000)
                with st.form(f"form-{iid}-{ver}"):
                    st.markdown('<h3 class="pk-subhead">Edit values</h3>', unsafe_allow_html=True)
                    st.caption("Edit any value, then save.")
                    hdr = pd.DataFrame([{k: getattr(inv, k) for k in HEADER}])
                    for k in ("subtotal", "tax", "total"):
                        hdr[k] = pd.to_numeric(hdr[k], errors="coerce")
                    hdr_ed = st.data_editor(hdr, hide_index=True, key=f"h-{iid}-{ver}", width="stretch")
                    it = pd.DataFrame([i.model_dump() for i in inv.items], columns=ITEM_COLS)
                    for k in ITEM_COLS[1:]:
                        it[k] = pd.to_numeric(it[k], errors="coerce")
                    it_ed = st.data_editor(it, hide_index=True, num_rows="dynamic", key=f"i-{iid}-{ver}", width="stretch")
                    save_col, cancel_col, _ = st.columns([1, 1, 3], gap="small")
                    saved = save_col.form_submit_button("Save", type="primary")
                    cancelled = cancel_col.form_submit_button("Cancel")
                if cancelled:
                    set_state(editing=None)
                    st.rerun()
                if saved:
                    row = {k: clean(v) for k, v in hdr_ed.iloc[0].items()}
                    row["items"] = [{k: clean(v) for k, v in r.items()} for r in it_ed.to_dict("records")
                                    if clean(r.get("description"))]
                    try:
                        new_inv = Invoice.model_validate(row)
                    except Exception as err:
                        st.error(f"Invalid values: {str(err)[:200]}")
                    else:
                        update_invoice(iid, new_inv)
                        set_state(editing=None)
                        st.rerun()
    if total_n > limit:
        st.button("Show more", on_click=set_state, kwargs={"hist_limit": limit + 20})


# ------------------------------------------------------------------------------------------ Usage
def page_usage():
    with st.container(border=True, key="card_5"):
        title("Usage & cost", "How much the AI has been used. Numbers only, no document content.")
        
    s = stats()
    a, b, c, d = st.columns(4, gap="medium")
    a.metric("Requests", s["requests"])
    b.metric("From cache", s["served_from_cache"])
    c.metric("Avg latency", f"{s['avg_latency_s']} s")
    d.metric("Avg cost / doc", f"${s['avg_cost_per_doc_usd']}")
    st.caption(f"Total estimated cost: ${s['total_cost_usd']} · Avg attempts per request: {s['avg_attempts']} "
               "(above 1 means retries after rate limits or invalid output). Costs are estimates from token counts.")


{"Extract": page_extract, "History": page_history, "Usage & cost": page_usage}[page]()