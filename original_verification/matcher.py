"""Content matcher: decides whether two readable texts describe the same paper.

Pure Python (no Frappe) so it is unit testable. It compares the things that identify a business
document: amounts, dates, long numbers (invoice / VAT / reference numbers) and the words used.
It is a screening aid, not proof of authenticity: a person still takes the decision.
"""

import re
import unicodedata
from decimal import Decimal

MIN_TEXT = 25
MAX_CHARS = 60000
_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_SEP = str.maketrans({"٫": ".", "٬": ",", "،": ","})

_DATE_DMY = re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})(?!\d)")
_DATE_YMD = re.compile(r"(?<!\d)(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)")
_AMOUNT = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d|\.\d)")
_LONGNUM = re.compile(r"(?<![\d])\d{6,}(?!\d)")
_WORD = re.compile(r"[^\W\d_]{3,}")


def normalize(text: str) -> str:
	t = unicodedata.normalize("NFKC", text or "")
	t = "".join(c for c in t if unicodedata.category(c) != "Cf")
	return t.translate(_DIG).translate(_SEP)[:MAX_CHARS]


def _iso(y, m, d):
	y, m, d = int(y), int(m), int(d)
	if m > 12 and d <= 12:
		m, d = d, m
	if 1 <= m <= 12 and 1 <= d <= 31 and 1990 <= y <= 2100:
		return f"{y:04d}-{m:02d}-{d:02d}"


def signals(text: str) -> dict:
	"""{'date': {...}, 'amount': {...}, 'number': {...}, 'words': {...}}"""
	t = normalize(text)
	dates = set()
	for m in _DATE_YMD.finditer(t):
		v = _iso(m.group(1), m.group(2), m.group(3))
		dates.add(v) if v else None
	for m in _DATE_DMY.finditer(t):
		v = _iso(m.group(3), m.group(2), m.group(1))
		dates.add(v) if v else None
	t = _DATE_YMD.sub(" ", _DATE_DMY.sub(" ", t))
	amounts = {format(Decimal(a.replace(",", "")), ".2f") for a in _AMOUNT.findall(t)}
	t = _AMOUNT.sub(" ", t)
	numbers = set(_LONGNUM.findall(t))
	words = {w.lower() for w in _WORD.findall(t)}
	return {"date": dates, "amount": amounts, "number": numbers, "words": words}


def _contain(a: set, b: set):
	if not a or not b:
		return None
	return len(a & b) / min(len(a), len(b))


def compare_texts(text_a: str, text_b: str) -> dict:
	"""Returns verdict in {'same','partial','different','unreadable'} plus the evidence."""
	if len(normalize(text_a).strip()) < MIN_TEXT or len(normalize(text_b).strip()) < MIN_TEXT:
		return {"verdict": "unreadable", "score": 0.0, "only_a": [], "only_b": [], "shared": [],
			"note": "Not enough readable text in one of the files."}
	a, b = signals(text_a), signals(text_b)
	sig_a = {f"{k} {v}" for k in ("date", "amount", "number") for v in a[k]}
	sig_b = {f"{k} {v}" for k in ("date", "amount", "number") for v in b[k]}
	sig_c = _contain(sig_a, sig_b)
	amt_c = _contain(a["amount"], b["amount"])
	word_c = _contain(a["words"], b["words"]) or 0.0
	score = word_c if sig_c is None else 0.6 * sig_c + 0.4 * word_c
	verdict = "same" if score >= 0.75 else "partial" if score >= 0.4 else "different"
	if verdict == "same" and amt_c is not None:
		# same-looking text but the money does not agree. The largest amount is normally the grand total,
		# so it must appear on both sides.
		top_a, top_b = max(a["amount"], key=Decimal), max(b["amount"], key=Decimal)
		if amt_c < 0.6 or top_a not in b["amount"] or top_b not in a["amount"]:
			verdict = "partial"
	if verdict == "different" and a["amount"] and b["amount"]:
		# same grand total and at least one more shared amount: probably the same purchase shown in two documents
		if max(a["amount"], key=Decimal) == max(b["amount"], key=Decimal) and len(a["amount"] & b["amount"]) >= 2:
			verdict = "partial"
	note = "" if sig_c is not None else "No amounts, dates or reference numbers to compare; judged on wording only."
	return {
		"verdict": verdict, "score": round(score, 2), "note": note,
		"only_a": sorted(sig_a - sig_b)[:12], "only_b": sorted(sig_b - sig_a)[:12],
		"shared": sorted(sig_a & sig_b)[:12],
	}
