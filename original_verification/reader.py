"""Turns an attachment into text so it can be compared: PDF text, OCR for pictures and scanned PDFs,
Excel / Word / CSV, and (optionally) Claude AI for anything the built-in readers cannot read.

No Frappe imports: configuration is passed in as a dict
  {"reader": "Built-in" | "OCR" | "Claude AI", "api_key": str, "model": str}
"""

import base64
import io
import re
import threading
from html import unescape

from original_verification import matcher, preview

MAX_AI_BYTES = 20 * 1024 * 1024
API_URL = "https://api.anthropic.com/v1/messages"
PROMPT = (
	"Transcribe all the text visible in this document exactly as written (Arabic and English). "
	"Keep every number, date, invoice number, VAT number and amount exactly as printed. "
	"Output only the transcription, with no commentary."
)


def _strip_html(h: str) -> str:
	return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", h or ""))).strip()


# ----------------------------------------------------------------------- PDF
def _pdf_text(content: bytes):
	try:
		from pypdf import PdfReader
	except ImportError:
		return "", None
	try:
		r = PdfReader(io.BytesIO(content))
		return "\n".join((p.extract_text() or "") for p in r.pages[:30]), r
	except Exception:
		return "", None


def _pdf_images(reader, limit=8):
	"""Embedded page pictures of a scanned PDF (no poppler needed)."""
	out = []
	try:
		for page in reader.pages[:limit]:
			for img in page.images:
				out.append(img.data)
				if len(out) >= limit:
					return out
	except Exception:
		pass
	return out


# ----------------------------------------------------------------------- OCR / AI
def _prepare_image(content: bytes):
	"""Upright, RGB JPEG at a size every reader accepts. Falls back to the raw bytes without Pillow."""
	try:
		from PIL import Image, ImageOps

		im = ImageOps.exif_transpose(Image.open(io.BytesIO(content)))
		im = im.convert("RGB")
		im.thumbnail((2400, 2400))
		buf = io.BytesIO()
		im.save(buf, "JPEG", quality=88)
		return buf.getvalue(), "image/jpeg"
	except Exception:
		return None, None


_RAPID = {"engine": None, "tried": False}
_RAPID_LOCK = threading.Lock()


def _rapid():
	"""RapidOCR: pure pip package, models included, no system program needed. Loaded once per worker."""
	if not _RAPID["tried"]:
		with _RAPID_LOCK:
			if not _RAPID["tried"]:
				try:
					from rapidocr_onnxruntime import RapidOCR

					_RAPID["engine"] = RapidOCR()
				except Exception:
					_RAPID["engine"] = None
				_RAPID["tried"] = True
	return _RAPID["engine"]


def tesseract_available() -> bool:
	try:
		import pytesseract

		pytesseract.get_tesseract_version()
		return True
	except Exception:
		return False


def engines() -> dict:
	return {"rapidocr": _rapid() is not None, "tesseract": tesseract_available()}


def _pil_gray(content: bytes, min_width: int):
	from PIL import Image, ImageOps

	im = ImageOps.exif_transpose(Image.open(io.BytesIO(content))).convert("RGB")
	if im.width < min_width:
		f = min(4, min_width / im.width)
		im = im.resize((int(im.width * f), int(im.height * f)), Image.LANCZOS)
	return im


def _ocr_rapid(content: bytes) -> str:
	import numpy as np

	eng = _rapid()
	im = _pil_gray(content, 1000)
	with _RAPID_LOCK:  # one image at a time per worker: predictable memory use
		result, _t = eng(np.array(im))
	return "\n".join(r[1] for r in (result or []))


def _ocr_tesseract(content: bytes) -> str:
	import pytesseract
	from PIL import ImageOps

	im = ImageOps.autocontrast(_pil_gray(content, 1600).convert("L"))
	langs = set()
	try:
		langs = set(pytesseract.get_languages(config=""))
	except Exception:
		pass
	return pytesseract.image_to_string(im, lang="+".join(l for l in ("ara", "eng") if l in langs) or "eng")


def _ocr(content: bytes):
	"""-> (text, engine name). RapidOCR first; Tesseract if RapidOCR could not be loaded."""
	if _rapid() is not None:
		return _ocr_rapid(content), "OCR (RapidOCR)"
	if tesseract_available():
		return _ocr_tesseract(content), "OCR (Tesseract)"
	raise RuntimeError("no OCR engine is installed (install rapidocr-onnxruntime)")


def _ai(content: bytes, kind: str, cfg: dict) -> str:
	import requests

	if len(content) > MAX_AI_BYTES:
		raise ValueError("file too large for AI reading")
	if kind == "pdf":
		block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(content).decode()}}
	else:
		jpg, mime = _prepare_image(content)
		if not jpg:
			raise ValueError("image could not be prepared")
		block = {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(jpg).decode()}}
	r = requests.post(
		API_URL,
		headers={"x-api-key": cfg["api_key"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
		json={"model": cfg.get("model") or "claude-sonnet-5-5", "max_tokens": 4000,
			"messages": [{"role": "user", "content": [block, {"type": "text", "text": PROMPT}]}]},
		timeout=60,
	)
	r.raise_for_status()
	return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


def _mode(cfg):
	"""'text' | 'ocr' | 'ai'. Old value 'Built-in + Tesseract OCR' means ocr."""
	r = cfg.get("reader", "OCR")
	return "ai" if r == "Claude AI" else "text" if r == "Built-in" else "ocr"


def _read_picture(content: bytes, kind: str, cfg: dict):
	"""Pictures and scanned pages. Claude AI first when chosen (best accuracy), OCR otherwise or as the fallback."""
	mode = _mode(cfg)
	text, method, note = "", "none", ""
	if mode == "ai":
		if cfg.get("api_key"):
			try:
				return _ai(content, kind, cfg), "Claude AI", ""
			except Exception as e:
				note = f"AI reading failed ({str(e)[:100]}); used OCR instead. "
		else:
			note = "No Anthropic API key is saved; used OCR instead. "
	if mode in ("ocr", "ai"):
		try:
			text, method = _ocr(content)
		except Exception as e:
			return "", "none", note + f"OCR is not available: {str(e)[:120]}"
		if not text.strip():
			note += "OCR ran but could not read any text (picture too small, blurry or dark). Use a clearer scan or the Claude AI reader."
		return text, method, note.strip()
	return "", "none", ("This is a picture or scan. In Original Verification Settings choose 'OCR' or 'Claude AI' so it can be read.")


# ----------------------------------------------------------------------- entry point
def extract(filename: str, content: bytes, cfg: dict) -> dict:
	"""-> {'text', 'method', 'note'}. Never raises: problems are reported in 'note'."""
	kind = preview.kind_of(filename)
	try:
		if kind == "pdf":
			text, rdr = _pdf_text(content)
			if len(matcher.normalize(text).strip()) >= 80:
				return {"text": text, "method": "PDF text", "note": ""}
			# scanned PDF
			if _mode(cfg) == "ai" and cfg.get("api_key"):
				try:
					return {"text": _ai(content, "pdf", cfg), "method": "Claude AI", "note": ""}
				except Exception as e:
					ai_note = f"AI reading failed ({str(e)[:100]}); used OCR instead. "
			else:
				ai_note = ""
			if _mode(cfg) == "text":
				return {"text": text, "method": "none", "note": "This PDF is a scan (no text inside). Choose 'OCR' or 'Claude AI' in settings."}
			parts, method, note = [], "none", ""
			for data in _pdf_images(rdr)[:6]:
				try:
					t, m = _ocr(data)
					parts.append(t); method = m
				except Exception as e:
					note = f"OCR is not available: {str(e)[:100]}"
					break
			if not any(p.strip() for p in parts) and not note:
				note = "OCR could not read the scanned pages."
			return {"text": "\n".join(parts), "method": method, "note": (ai_note + note).strip()}
		if kind == "image":
			t, m, n = _read_picture(content, "image", cfg)
			return {"text": t, "method": m, "note": n}
		if kind == "office":
			return {"text": _strip_html(preview.render(filename, content)), "method": "document text", "note": ""}
		return {"text": "", "method": "none", "note": "This file type cannot be read automatically."}
	except Exception as e:
		return {"text": "", "method": "none", "note": f"Could not read the file: {str(e)[:120]}"}
