# ============================================================
# NEXORA - COURSE CERTIFICATES
# ============================================================
#
# A certificate is issued only by the server, only for a course whose
# completion is in the learner's records (every lesson completed, every
# module assessment passed, the final assessment passed: progress.py),
# only to a registered account, and only once per learner and course.
#
#   eligibility  why a learner can or cannot receive the certificate
#   issue        the record: a random public id (NXC-XXXX-XXXX-XXXX), the
#                learner's display name, the course title and the local
#                completion date, frozen when issued
#   pdf          the certificate (reportlab): name, course, date, id and a
#                QR code with the verification address
#   verify       public: the name, course and date of a certificate id,
#                nothing else of the learner
#
# The verification address is NEXORA_PUBLIC_URL when it is set (the
# address other people can reach), otherwise the address the request came
# in on.

import io
import os
import re
import secrets
from contextlib import contextmanager
from datetime import datetime
from threading import Lock

from flask import Blueprint, Response, redirect, render_template, request

import achievements
import courses
import identity
import learner_store as store
import progress

SCHEMA = """
CREATE TABLE IF NOT EXISTS certificates (
    certificate_id TEXT PRIMARY KEY,
    learner_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    learner_name TEXT NOT NULL,
    course_title TEXT NOT NULL,
    completed_on TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    UNIQUE (learner_id, course_id)
);
"""

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"          # Crockford base 32: no I, L, O, U
ID_PATTERN = re.compile(r"^NXC-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$")

_ready = set()
_ready_lock = Lock()

pages = Blueprint("certificate_pages", __name__)


@contextmanager
def connect():
    import config
    with store.connect() as db:
        if config.LEARNERS_PATH not in _ready:
            with _ready_lock:
                db.executescript(SCHEMA)
                _ready.add(config.LEARNERS_PATH)
        yield db


def new_id():
    raw = "".join(secrets.choice(ALPHABET) for _ in range(12))        # 60 random bits
    return f"NXC-{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def normalise_id(text):
    """An id as typed (any case, spaces, the confusable letters) in its canonical form, or None."""

    raw = re.sub(r"[\s-]", "", str(text or "")).upper()
    raw = raw.translate(str.maketrans({"I": "1", "L": "1", "O": "0"}))
    if raw.startswith("NXC"):
        raw = raw[3:]
    if len(raw) != 12:
        return None
    cert_id = f"NXC-{raw[:4]}-{raw[4:8]}-{raw[8:]}"
    return cert_id if ID_PATTERN.match(cert_id) else None


# ------------------------------------------------------------
# RECORDS
# ------------------------------------------------------------

def _row(db, sql, args):
    row = db.execute(sql, args).fetchone()
    return dict(row) if row else None


def for_course(learner, course_id):
    with connect() as db:
        return _row(db, "SELECT * FROM certificates WHERE learner_id = ? AND course_id = ?", (learner, course_id))


def mine(learner):
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM certificates WHERE learner_id = ? ORDER BY issued_at DESC",
                                            (learner,))]


def get(cert_id):
    cert_id = normalise_id(cert_id)
    if not cert_id:
        return None
    with connect() as db:
        return _row(db, "SELECT * FROM certificates WHERE certificate_id = ?", (cert_id,))


def display_name(learner):
    if identity.kind(learner) != "user":
        return None
    import accounts
    with accounts.connect() as db:
        row = db.execute("SELECT display_name FROM users WHERE user_id = ?", (learner[len("user-"):],)).fetchone()
    return row[0] if row else None


def own_view(cert, base_url=None):
    """A certificate as its owner sees it."""

    view = {"certificate_id": cert["certificate_id"], "course_id": cert["course_id"],
            "course_title": cert["course_title"], "learner_name": cert["learner_name"],
            "completed_on": cert["completed_on"], "issued_at": cert["issued_at"],
            "pdf_url": f"/api/v1/me/certificates/{cert['certificate_id']}/pdf",
            "verify_path": f"/verify/{cert['certificate_id']}"}
    if base_url:
        view["verify_url"] = verify_url(cert["certificate_id"], base_url)
    return view


def public_view(cert):
    """What anyone with the id may see: the name, the course and the date."""

    return {"valid": True, "certificate_id": cert["certificate_id"], "name": cert["learner_name"],
            "course": cert["course_title"], "completed_on": cert["completed_on"]}


# ------------------------------------------------------------
# ELIGIBILITY AND ISSUING
# ------------------------------------------------------------

class CertificateError(Exception):
    def __init__(self, message, status=409, reason="not_eligible"):
        super().__init__(message)
        self.status = status
        self.reason = reason


def eligibility(learner, course_id, base_url=None):
    """
    {state, reason, ...} for one course:
      issued        the certificate exists (certificate)
      ready         completed by an account: it can be issued now (name)
      needs_account completed, but certificates are for registered learners
      not_completed the course is not completed yet (progress)
      not_offered   this course gives no certificate
    Raises CertificateError(404) for an unknown course.
    """

    course = courses.get_course(course_id)
    if course is None:
        raise CertificateError("There is no such course.", 404, "unknown_course")
    existing = for_course(learner, course_id)
    if existing:
        return {"state": "issued", "reason": "Your certificate for this course has been issued.",
                "certificate": own_view(existing, base_url)}
    if not course["rules"]["certificate"]["available"]:
        return {"state": "not_offered", "reason": "This course does not give a certificate."}
    view = progress.course_view(learner, course_id)
    if not view["completed"]:
        return {"state": "not_completed", "progress": view["progress"]["percent"],
                "reason": "The certificate is issued when every lesson is completed, every module assessment "
                          "is passed and the final assessment is passed."}
    name = display_name(learner)
    if not name:
        return {"state": "needs_account",
                "reason": "Certificates are issued to registered learners. Sign up or log in and bring this "
                          "course's progress with you to receive yours."}
    return {"state": "ready", "name": name, "completed_on": completion_date(learner, view["completed_at"]),
            "reason": "You have completed this course. Your certificate is ready to be issued."}


def completion_date(learner, completed_at):
    """The completion day in the learner's time zone (as their streak days are)."""
    return achievements.local_date(completed_at, achievements.timezone_of(learner, None))


def issue(learner, course_id, base_url=None):
    """(certificate, created). Raises CertificateError unless the learner is eligible."""

    state = eligibility(learner, course_id, base_url)
    if state["state"] == "issued":
        return state["certificate"], False
    if state["state"] != "ready":
        raise CertificateError(state["reason"], 403 if state["state"] == "needs_account" else 409, state["state"])
    view = progress.course_view(learner, course_id)
    course = courses.get_course(course_id)
    with connect() as db:
        for _ in range(5):
            cert_id = new_id()
            if db.execute("SELECT 1 FROM certificates WHERE certificate_id = ?", (cert_id,)).fetchone():
                continue
            db.execute("INSERT OR IGNORE INTO certificates (certificate_id, learner_id, course_id, learner_name, "
                       "course_title, completed_on, completed_at, issued_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (cert_id, learner, course_id, state["name"], course["title"], state["completed_on"],
                        view["completed_at"], store.now()))
            break
    cert = for_course(learner, course_id)          # the one stored, even if two requests raced
    return own_view(cert, base_url), True


# ------------------------------------------------------------
# THE PDF
# ------------------------------------------------------------

GREEN = "#35B56A"
GREEN_DARK = "#238B50"
GREEN_LIGHT = "#43BD75"
INK = "#111111"
MUTED = "#5B635D"
PAPER = "#F7F8F6"

# Unicode fonts tried in order (Windows, Linux, macOS); Helvetica (Latin-1 only) is the last resort
FONT_CANDIDATES = [
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
]
# extra fonts for names in other scripts
NAME_FALLBACKS = [
    "C:/Windows/Fonts/Nirmala.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/YuGothM.ttc",
    "C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/tahoma.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]

_fonts = {}
_fonts_lock = Lock()


def _register(name, path):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if name in _fonts:
        return _fonts[name]
    try:
        font = TTFont(name, path, subfontIndex=0) if path.lower().endswith(".ttc") else TTFont(name, path)
        pdfmetrics.registerFont(font)
        _fonts[name] = font
    except Exception:  # noqa: BLE001 - a missing or unreadable font: try the next one
        _fonts[name] = None
    return _fonts[name]


def fonts():
    """(regular, bold) font names: the first Unicode pair found, else Helvetica."""

    with _fonts_lock:
        for index, (regular, bold) in enumerate(FONT_CANDIDATES):
            if os.path.exists(regular) and os.path.exists(bold):
                if _register(f"NxSans{index}", regular) and _register(f"NxSansBold{index}", bold):
                    return f"NxSans{index}", f"NxSansBold{index}"
    return "Helvetica", "Helvetica-Bold"


def _covered(font_name, text):
    font = _fonts.get(font_name)
    if font is None:
        return sum(1 for ch in text if ord(ch) < 256)
    widths = font.face.charWidths
    return sum(1 for ch in text if ord(ch) in widths or ch.isspace())


def name_font(text, preferred):
    """A font with every letter of the name (the certificate's own if it can), else the one with most."""

    best, most = preferred, _covered(preferred, text)
    if most == len(text):
        return preferred
    with _fonts_lock:
        for index, path in enumerate(NAME_FALLBACKS):
            name = f"NxName{index}"
            if os.path.exists(path) and _register(name, path):
                have = _covered(name, text)
                if have == len(text):
                    return name
                if have > most:
                    best, most = name, have
    return best


def verify_url(cert_id, base_url):
    import config
    base = (config.PUBLIC_URL or base_url or "").rstrip("/")
    return f"{base}/verify/{cert_id}"


def _fit(canvas, text, font, size, max_width, smallest=14):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    while size > smallest and stringWidth(text, font, size) > max_width:
        size -= 1
    return size


def _lines(text, font, size, max_width):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if line and stringWidth(trial, font, size) > max_width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + ([line] if line else [])


def human_date(iso_day):
    day = datetime.strptime(iso_day, "%Y-%m-%d")
    return f"{day.day} {day.strftime('%B %Y')}"


def pdf(cert, base_url):
    """The certificate as PDF bytes (A4 landscape)."""

    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen.canvas import Canvas

    regular, bold = fonts()
    width, height = landscape(A4)
    buffer = io.BytesIO()
    c = Canvas(buffer, pagesize=(width, height), invariant=1)
    c.setTitle(f"Certificate of Completion: {cert['course_title']}")
    c.setAuthor("NEXORA")
    c.setSubject(f"Certificate {cert['certificate_id']}")

    # paper, frame and the green band
    c.setFillColor(HexColor(PAPER))
    c.rect(0, 0, width, height, stroke=0, fill=1)
    margin = 26
    c.setFillColor(white)
    c.setStrokeColor(HexColor(GREEN))
    c.setLineWidth(1.5)
    c.roundRect(margin, margin, width - 2 * margin, height - 2 * margin, 14, stroke=1, fill=1)
    c.saveState()
    frame = c.beginPath()
    frame.roundRect(margin, margin, width - 2 * margin, height - 2 * margin, 14)
    c.clipPath(frame, stroke=0, fill=0)                 # the band follows the rounded corners
    band = c.beginPath()
    band.rect(margin, height - margin - 12, width - 2 * margin, 12)
    c.clipPath(band, stroke=0, fill=0)
    c.linearGradient(margin, 0, width - margin, 0, (HexColor(GREEN_LIGHT), HexColor(GREEN_DARK)), extend=False)
    c.restoreState()

    centre = width / 2
    text_width = width - 2 * margin - 120

    # the brand
    c.setFillColor(HexColor(GREEN_DARK))
    c.setFont(bold, 15)
    c.drawCentredString(centre, height - 86, "N E X O R A")
    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 10)
    c.drawCentredString(centre, height - 102, "Personalized learning")

    # the title
    c.setFillColor(HexColor(INK))
    c.setFont(bold, 34)
    c.drawCentredString(centre, height - 160, "Certificate of Completion")
    c.setStrokeColor(HexColor(GREEN))
    c.setLineWidth(2)
    c.line(centre - 60, height - 176, centre + 60, height - 176)

    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 13)
    c.drawCentredString(centre, height - 214, "This certifies that")

    # the learner's name
    name = cert["learner_name"]
    font = name_font(name, bold)
    size = _fit(c, name, font, 36, text_width)
    c.setFillColor(HexColor(INK))
    c.setFont(font, size)
    c.drawCentredString(centre, height - 262, name)

    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 13)
    c.drawCentredString(centre, height - 298, "has completed the course")

    # the course: up to two lines
    title = cert["course_title"]
    size = 24
    lines = _lines(title, bold, size, text_width)
    while len(lines) > 2 and size > 14:
        size -= 2
        lines = _lines(title, bold, size, text_width)
    c.setFillColor(HexColor(GREEN_DARK))
    c.setFont(bold, size)
    y = height - 334
    for line in lines[:2]:
        c.drawCentredString(centre, y, line)
        y -= size + 6

    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 13)
    c.drawCentredString(centre, y - 12, f"Completed on {human_date(cert['completed_on'])}")

    # the id and the QR code with the verification address
    url = verify_url(cert["certificate_id"], base_url)
    qr_size = 96
    widget = QrCodeWidget(url, barLevel="M")
    x0, y0, x1, y1 = widget.getBounds()
    drawing = Drawing(qr_size, qr_size, transform=[qr_size / (x1 - x0), 0, 0, qr_size / (y1 - y0), 0, 0])
    drawing.add(widget)
    qr_x, qr_y = width - margin - 34 - qr_size, margin + 30
    renderPDF.draw(drawing, c, qr_x, qr_y)

    left = margin + 40
    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 9)
    c.drawString(left, margin + 86, "CERTIFICATE ID")
    c.setFillColor(HexColor(INK))
    c.setFont(bold, 14)
    c.drawString(left, margin + 68, cert["certificate_id"])
    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 9)
    c.drawString(left, margin + 48, "Verify this certificate by scanning the code or at")
    c.setFillColor(HexColor(GREEN_DARK))
    c.drawString(left, margin + 35, url)
    c.setFillColor(HexColor(MUTED))
    c.setFont(regular, 8)
    c.drawRightString(qr_x + qr_size, qr_y - 12, "Scan to verify")

    c.showPage()
    c.save()
    return buffer.getvalue()


# ------------------------------------------------------------
# THE PUBLIC VERIFICATION PAGE
# ------------------------------------------------------------

@pages.route("/verify", methods=["GET"])
def verify_form():
    typed = request.args.get("id")
    if typed:
        cert_id = normalise_id(typed)
        if cert_id:
            return redirect(f"/verify/{cert_id}")
        return render_template("verify.html", state="malformed", typed=typed[:40]), 404
    return render_template("verify.html", state="ask", typed="")


@pages.route("/verify/<path:typed>", methods=["GET"])
def verify_page(typed):
    cert = get(typed)
    if cert is None:
        return render_template("verify.html", state="unknown", typed=typed[:40]), 404
    if cert["certificate_id"] != typed:
        return redirect(f"/verify/{cert['certificate_id']}")
    view = public_view(cert)
    return render_template("verify.html", state="valid", cert=view, date=human_date(view["completed_on"]),
                           typed=view["certificate_id"])


def init_app(app):
    app.register_blueprint(pages)


def base_url():
    return request.url_root


def pdf_response(cert):
    body = pdf(cert, base_url())
    return Response(body, mimetype="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="NEXORA-certificate-{cert["certificate_id"]}.pdf"',
        "Cache-Control": "private, no-store"})
