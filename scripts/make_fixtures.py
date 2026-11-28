"""Generate synthetic fixtures: DOCX, XLSX, text PDF, scanned PDF, PNG, DOC, XLS."""
import os

FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures")
os.makedirs(FIX, exist_ok=True)

RU_TEXT = "Договор поставки оборудования № 42. Предмет договора — поставка оборудования. Оплата в течение 30 дней."
TABLE_ROWS = [("Наименование", "Кол-во", "Цена"), ("Насос НМ-100", "2", "150000"), ("Клапан КД-50", "10", "12000")]

# DOCX (text + table)
from docx import Document

doc = Document()
doc.add_heading("Договор поставки оборудования № 42", level=1)
doc.add_paragraph(RU_TEXT)
t = doc.add_table(rows=1 + len(TABLE_ROWS[1:]), cols=3)
for j, h in enumerate(TABLE_ROWS[0]):
    t.rows[0].cells[j].text = h
for i, row in enumerate(TABLE_ROWS[1:], start=1):
    for j, v in enumerate(row):
        t.rows[i].cells[j].text = v
doc.save(os.path.join(FIX, "contract.docx"))

# XLSX (two sheets)
from openpyxl import Workbook

wb = Workbook()
ws = wb.active
ws.title = "Спецификация"
for row in TABLE_ROWS:
    ws.append(row)
ws2 = wb.create_sheet("Условия")
ws2.append(["Параметр", "Значение"])
ws2.append(["Оплата", "30 дней"])
ws2.append(["Поставка", "оборудования"])
wb.save(os.path.join(FIX, "spec.xlsx"))

# Text PDF
import glob

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

dejavu = glob.glob("/usr/share/fonts/**/DejaVuSans.ttf", recursive=True)
if dejavu:
    pdfmetrics.registerFont(TTFont("DVS", dejavu[0]))
    font = "DVS"
else:
    font = "Helvetica"  # fallback: latin-only text below
from reportlab.pdfgen import canvas

c = canvas.Canvas(os.path.join(FIX, "contract_text.pdf"), pagesize=A4)
c.setFont(font, 12)
c.drawString(50, 800, "Договор поставки оборудования № 42" if font == "DVS" else "Contract N42")
c.drawString(50, 780, RU_TEXT[:80] if font == "DVS" else "Equipment supply contract N42")
c.drawString(50, 760, "Насос НМ-100 кол-во 2 цена 150000" if font == "DVS" else "Pump NM-100 qty 2 price 150000")
c.save()

# Scanned PDF (image-only) + PNG: render text as image via PIL (Cyrillic font!)
import glob as _glob

from PIL import Image, ImageDraw, ImageFont

_dvs = _glob.glob("/usr/share/fonts/**/DejaVuSans.ttf", recursive=True)
_font = ImageFont.truetype(_dvs[0], 44) if _dvs else ImageFont.load_default()
img = Image.new("RGB", (1400, 700), "white")
d = ImageDraw.Draw(img)
d.text((60, 60), "Акт выполненных работ № 7", fill="black", font=_font)
d.text((60, 160), "Поставка оборудования выполнена.", fill="black", font=_font)
d.text((60, 260), "Насос НМ-100 в количестве 2 штук.", fill="black", font=_font)
img.save(os.path.join(FIX, "act_scan.png"))
img.save(os.path.join(FIX, "act_scan.pdf"), "PDF")

# Legacy DOC / XLS via LibreOffice if present, else python-level OLE note
import shutil
import subprocess

if shutil.which("soffice"):
    subprocess.run(["soffice", "--headless", "--convert-to", "doc",
                    "--outdir", FIX, os.path.join(FIX, "contract.docx")],
                   capture_output=True, timeout=120)
    subprocess.run(["soffice", "--headless", "--convert-to", "xls",
                    "--outdir", FIX, os.path.join(FIX, "spec.xlsx")],
                   capture_output=True, timeout=120)
    # normalize names
    for _a, _b in [("contract.doc", "contract.doc"), ("spec.xls", "spec.xls")]:
        pass
    print("legacy fixtures converted via LibreOffice")
else:
    print("WARN: soffice not found — DOC/XLS fixtures skipped (docker build covers them)")

print("fixtures in", FIX, sorted(os.listdir(FIX)))
