"""CV-02: OCR helpers for scanned / image-only PDFs."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.cv_engine import extract


def test_ocr_pdf_caps_pages_and_uses_tesseract_config(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = [MagicMock(name=f"page-{i}") for i in range(12)]
    for page in pages:
        rendered = MagicMock()
        image = MagicMock()
        image.mode = "RGB"
        rendered.to_pil.return_value = image
        page.render.return_value = rendered

    doc = MagicMock()
    doc.__len__.return_value = 12
    doc.__getitem__.side_effect = pages.__getitem__
    doc.close = MagicMock()

    pdfium = MagicMock()
    pdfium.PdfDocument.return_value = doc
    tess = MagicMock()
    tess.image_to_string.return_value = "OCR line"

    monkeypatch.setitem(__import__("sys").modules, "pypdfium2", pdfium)
    monkeypatch.setitem(__import__("sys").modules, "pytesseract", tess)
    # Force import path inside _ocr_pdf
    monkeypatch.setattr(extract, "OCR_MAX_PAGES", 3)

    text = extract._ocr_pdf(b"%PDF-fake")
    assert "OCR line" in text
    assert tess.image_to_string.call_count == 3
    kwargs = tess.image_to_string.call_args.kwargs
    assert kwargs.get("config") == extract.OCR_TESSERACT_CONFIG
    doc.close.assert_called_once()
