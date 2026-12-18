"""Renders sample certificates and checks them as a reader would.

python tools/check_certificate_pdf.py [--out folder]

For each sample (a usual name, a long course title, names in other
scripts) the PDF is written, opened in headless Chrome's PDF viewer,
screenshotted, and its QR code decoded with OpenCV: the code must hold
exactly the verification address printed under it. Needs Chrome and
opencv-python; nothing is sent anywhere.
"""

import argparse
import asyncio
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "tools", "ui_test"))

import certificates  # noqa: E402

BASE = "http://localhost:5000/"
SAMPLES = [
    ("usual", "Evangelin Vinisha R", "Object-Oriented Programming"),
    ("long-title", "Alexandria Montgomery-Fitzgerald Okonkwo",
     "Data Structures and Algorithms: From Arrays and Linked Lists to Graphs, Heaps and Dynamic Programming"),
    ("accents", "Zoë Ångström-Núñez", "Web Development"),
    ("tamil", "எவாஞ்சலின் வினிஷா", "Python Programming"),
    ("chinese", "李小龍", "Database Systems"),
]


def decode(png):
    import cv2
    image = cv2.imread(png)
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
    if not text:
        # the viewer's toolbar and margins can confuse the detector: try the right half, enlarged
        h, w = image.shape[:2]
        part = cv2.resize(image[h // 2:, w // 2:], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        text, _, _ = cv2.QRCodeDetector().detectAndDecode(part)
    return text


async def shoot(items):
    from cdp import Browser
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(2200, 1700)
        for pdf_path, png_path in items:
            await page.goto("file:///" + pdf_path.replace("\\", "/") + "#view=Fit")
            await asyncio.sleep(2.5)
            await page.screenshot(png_path)
    finally:
        browser.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=tempfile.mkdtemp(prefix="nexora-certs-"))
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)

    items, expected = [], {}
    for key, name, course in SAMPLES:
        cert = {"certificate_id": certificates.new_id(), "learner_name": name, "course_title": course,
                "completed_on": "2026-10-11"}
        pdf_path = os.path.join(args.out, f"{key}.pdf")
        with open(pdf_path, "wb") as handle:
            handle.write(certificates.pdf(cert, BASE))
        png_path = os.path.join(args.out, f"{key}.png")
        items.append((pdf_path, png_path))
        regular, bold = certificates.fonts()
        expected[png_path] = (key, certificates.verify_url(cert["certificate_id"], BASE),
                              certificates.name_font(name, bold))
    asyncio.run(shoot(items))

    failed = 0
    for _, png_path in items:
        key, url, font = expected[png_path]
        found = decode(png_path)
        ok = found == url
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {key:<11} name font {font:<12} QR -> {found or '(not decoded)'}")
    print(f"\nPDFs and screenshots in {args.out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
