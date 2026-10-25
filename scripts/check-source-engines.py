"""Actual Chromium, Tesseract and scanned PDF engines with fixed transport fixtures."""

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from PIL import Image, ImageDraw, ImageFont
from app.integrations.http import FetchResult
from app.sources import engines


def main():
    url = "https://fixture.example/product"
    html = b'<html><body><div id="target"></div><script>document.querySelector("#target").innerHTML="<table><tr><th>Height</th><td>53 mm</td></tr></table>";</script></body></html>'
    requests = []

    def transport(target, **kwargs):
        assert target == url, target
        requests.append(target)
        return FetchResult(target, 200, {"content-type": "text/html"}, html)

    engines.validate_public_url = lambda target: None
    engines.fetch = transport
    browser = engines.extract(url, render=True)
    assert any(v["raw_value"] == "53 mm" for v in browser["spec_candidates"]), browser
    image = Image.new("RGB", (900, 230), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 38)
    draw.text((40, 60), "Height", fill="black", font=font)
    draw.text((450, 60), "53 mm", fill="black", font=font)
    output = io.BytesIO()
    image.save(output, format="PNG")
    ocr = engines.ocr_image(output.getvalue(), "https://fixture.example/spec.png")
    assert "53" in json.dumps(ocr), ocr
    assert all(v["requires_review"] for v in ocr["spec_candidates"])
    scan = io.BytesIO()
    image.save(scan, format="PDF")
    pdf = engines.pdf_evidence(scan.getvalue(), "https://fixture.example/scan.pdf", 1)
    assert "53" in json.dumps(pdf), pdf
    assert pdf["page_count"] == 1
    print(
        json.dumps(
            {
                "chromium_js_table": True,
                "protected_transport_calls": len(requests),
                "image_ocr": True,
                "scanned_pdf_ocr": True,
                "ocr_requires_review": True,
            }
        )
    )


if __name__ == "__main__":
    main()
