"""Read-only HTML previews of Excel / Word / CSV files, so they can be compared like images and PDFs.

No Frappe imports, so it can be unit tested anywhere. Everything is HTML-escaped. Only text and
cell values are shown (no macros are run, no images or formatting are reproduced).
"""

import csv
import io
import os
import zipfile
from html import escape
from xml.etree import ElementTree as ET

MAX_ROWS, MAX_COLS, MAX_SHEETS = 500, 40, 10
MAX_XML = 20 * 1024 * 1024
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
OFFICE_EXT = (".xlsx", ".xlsm", ".xls", ".csv", ".docx")


def kind_of(name_or_url: str) -> str:
	ext = os.path.splitext((name_or_url or "").lower().split("?")[0])[1]
	if ext in IMAGE_EXT:
		return "image"
	if ext == ".pdf":
		return "pdf"
	if ext in OFFICE_EXT:
		return "office"
	return "other"


def _cell(v):
	if v is None:
		return ""
	if isinstance(v, float):
		return f"{v:.10g}"
	return str(v)


def _table(rows):
	body = "".join(
		"<tr>" + "".join(f"<td dir='auto'>{escape(_cell(c))}</td>" for c in r) + "</tr>" for r in rows
	)
	return f"<table>{body}</table>"


def _trim(rows):
	while rows and not any(c not in (None, "") for c in rows[-1]):
		rows.pop()
	return rows


def excel_html(content: bytes, ext: str) -> str:
	parts = []
	if ext in (".xlsx", ".xlsm"):
		from openpyxl import load_workbook

		wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
		for ws in wb.worksheets[:MAX_SHEETS]:
			rows = _trim([list(r) for r in ws.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True)])
			parts.append(f"<h6>{escape(ws.title)}</h6>" + (_table(rows) if rows else "<p class='text-muted'>(empty sheet)</p>"))
		wb.close()
	elif ext == ".xls":
		try:
			import xlrd
		except ImportError:
			return "<p>Preview of old .xls files needs the xlrd package. Download the file to view it.</p>"
		book = xlrd.open_workbook(file_contents=content)
		for sh in book.sheets()[:MAX_SHEETS]:
			rows = _trim([[sh.cell_value(r, c) for c in range(min(sh.ncols, MAX_COLS))] for r in range(min(sh.nrows, MAX_ROWS))])
			parts.append(f"<h6>{escape(sh.name)}</h6>" + (_table(rows) if rows else "<p class='text-muted'>(empty sheet)</p>"))
	else:  # csv
		text = None
		for enc in ("utf-8-sig", "cp1256", "latin-1"):
			try:
				text = content.decode(enc)
				break
			except UnicodeDecodeError:
				continue
		rows = _trim([r[:MAX_COLS] for _i, r in zip(range(MAX_ROWS), csv.reader(io.StringIO(text or "")))])
		parts.append(_table(rows) if rows else "<p class='text-muted'>(empty)</p>")
	note = f"<p class='text-muted small'>Showing up to {MAX_ROWS} rows and {MAX_COLS} columns per sheet.</p>"
	return "".join(parts) + note


def _para_text(p) -> str:
	out = []
	for node in p.iter():
		if node.tag == W + "t":
			out.append(node.text or "")
		elif node.tag == W + "tab":
			out.append("\t")
		elif node.tag in (W + "br", W + "cr"):
			out.append("\n")
	return "".join(out)


def docx_html(content: bytes) -> str:
	with zipfile.ZipFile(io.BytesIO(content)) as z:
		if z.getinfo("word/document.xml").file_size > MAX_XML:
			raise ValueError("Document is too large to preview")
		root = ET.fromstring(z.read("word/document.xml"))
	body = root.find(W + "body")
	html = []
	for el in (body if body is not None else []):
		if el.tag == W + "p":
			t = _para_text(el)
			html.append(f"<p dir='auto' style='white-space:pre-wrap'>{escape(t)}</p>" if t.strip() else "<br>")
		elif el.tag == W + "tbl":
			rows = [[" ".join(_para_text(p) for p in tc.iter(W + "p")) for tc in tr.findall(W + "tc")] for tr in el.iter(W + "tr")]
			html.append(_table(rows))
	return "".join(html) + "<p class='text-muted small'>Text and tables only; images and formatting are not shown.</p>" if html else "<p class='text-muted'>(no text found)</p>"


def render(filename: str, content: bytes) -> str:
	ext = os.path.splitext((filename or "").lower())[1]
	if ext == ".docx":
		return docx_html(content)
	if ext in (".xlsx", ".xlsm", ".xls", ".csv"):
		return excel_html(content, ext)
	if ext == ".doc":
		return "<p>Old .doc files cannot be previewed. Save as .docx or PDF, or download the file.</p>"
	raise ValueError("Unsupported file type")
