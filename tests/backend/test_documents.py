"""Reading PDF, Word, Excel and PowerPoint files."""

import zipfile
from datetime import date, datetime

import pytest
from openpyxl import Workbook
from test_tools import folder, use  # noqa: F401 - fixtures

from app.tools import documents
from app.tools.registry import ToolError

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def packed(path, **parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as file:
        for name, text in parts.items():
            file.writestr(name.replace("__", "/"), text)
    return path


def word(path, body):
    return packed(path, **{"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'})  # fmt: skip  # noqa: E501


def paragraph(text, style="", more=""):
    kind = f'<w:pStyle w:val="{style}"/>' if style else ""
    return f"<w:p><w:pPr>{kind}{more}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


def pdf(path, *pages):
    """A small but complete PDF with one line on each page."""
    count = len(pages)
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(count))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        content = f"BT /F1 12 Tf 72 700 Td ({text}) Tj ET" if text else ""
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + i * 2} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        ]
    data, places = b"%PDF-1.4\n", []
    for number, each in enumerate(objects, 1):
        places.append(len(data))
        data += f"{number} 0 obj\n{each}\nendobj\n".encode()
    start = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{place:010} 00000 n \n".encode() for place in places)
    data += (
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()
    )
    path.write_bytes(data)
    return path


async def test_a_word_file(use, folder):  # noqa: F811
    table = "".join(
        f"<w:tr><w:tc>{paragraph(a)}</w:tc><w:tc>{paragraph(b)}</w:tc></w:tr>"
        for a, b in [("Tea", "3"), ("Coffee", "4")]
    )
    word(
        folder / "plan.docx",
        paragraph("My plan", "Heading1")
        + paragraph("Milk", more="<w:numPr/>")
        + f"<w:tbl>{table}</w:tbl>"
        + "<w:p><w:r><w:t>Kept</w:t></w:r>"
        + "<w:del><w:r><w:delText>GONE</w:delText></w:r></w:del></w:p>"
        + f"<w:sdt><w:sdtContent>{paragraph('Inside')}</w:sdtContent></w:sdt>",
    )
    text = await use("read_file", path="plan.docx").run()
    assert text == "# My plan\n- Milk\nTea | 3\nCoffee | 4\nKept\nInside"
    assert "plan.docx" in await use("find_files", contains="coffee").run()


async def test_an_excel_file(use, folder):  # noqa: F811
    book = Workbook()
    sheet = book.active
    sheet.title = "Costs"
    sheet.append(["Item", "Price", "Day"])
    sheet.append(["Tea", 3.1, date(2026, 12, 26)])
    sheet["A5"], sheet["C5"] = "Total", datetime(2026, 12, 26, 9, 30)
    book.create_sheet("Notes").sheet_state = "hidden"
    book.save(folder / "costs.xlsx")
    lines = (await use("read_file", path="costs.xlsx").run()).splitlines()
    assert lines[1:4] == ["1: Item | Price | Day", "2: Tea | 3.1 | 2026-12-26",
                          "5: Total |  | 2026-12-26 09:30"]  # fmt: skip
    assert "“Costs”" in lines[0] and "“Notes”, hidden" in lines[4]


async def test_slides_come_in_the_order_of_the_show(use, folder):  # noqa: F811
    slide = f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><a:p><a:r><a:t>{{}}</a:t></a:r></a:p></p:sld>'
    ids = '<p:sldId id="1" r:id="b"/><p:sldId id="2" r:id="a"/>'
    packed(folder / "show.pptx", **{
        "ppt/presentation.xml": f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>',  # noqa: E501
        "ppt/_rels/presentation.xml.rels": '<R><x Id="a" Target="slides/slide1.xml"/><x Id="b" Target="/ppt/slides/slide2.xml"/></R>',  # noqa: E501
        "ppt/slides/slide1.xml": slide.format("Last"),
        "ppt/slides/slide2.xml": slide.format("First"),
    })  # fmt: skip
    text = await use("read_file", path="show.pptx").run()
    assert text == "# Slide 1 of 2\nFirst\n# Slide 2 of 2\nLast"


async def test_a_pdf(use, folder):  # noqa: F811
    pdf(folder / "letter.pdf", "Dear Anna", "")
    text = await use("read_file", path="letter.pdf").run()
    assert "# Page 1 of 2\nDear Anna\n# Page 2 of 2\n(No text." in text
    pdf(folder / "scan.pdf", "")
    with pytest.raises(ToolError, match="only pictures"):
        await use("read_file", path="scan.pdf").run()


async def test_long_documents_are_read_in_parts(use, folder):  # noqa: F811
    word(folder / "long.docx", "".join(paragraph(f"Paragraph {i}") for i in range(400)))
    first = await use("read_file", path="long.docx").run()
    line = int(first.split("start_line=")[1].split(".")[0])
    second = await use("read_file", path="long.docx", start_line=line).run()
    assert second.split("\n")[1] == f"Paragraph {line - 1}"
    word(folder / "long.docx", paragraph("Another text"))  # it is not remembered too long
    assert await use("read_file", path="long.docx").run() == "Another text"


async def test_files_that_cannot_be_read(use, folder, monkeypatch):  # noqa: F811
    (folder / "locked.docx").write_bytes(b"\xd0\xcf\x11\xe0" + b"x" * 100)
    (folder / "broken.pdf").write_bytes(b"not a pdf at all")
    (folder / "broken.xlsx").write_bytes(b"PK nonsense")
    (folder / "old.doc").write_bytes(b"x")
    (folder / "empty.docx").write_bytes(b"")
    word(folder / "huge.docx", paragraph("x" * 5000))
    monkeypatch.setattr(documents, "MAX_UNPACKED", 4000)
    for name, reason in [("locked.docx", "password"), ("broken.pdf", "damaged"),
                         ("broken.xlsx", "damaged"), ("old.doc", "old format"),
                         ("empty.docx", "empty"), ("huge.docx", "too large")]:  # fmt: skip
        with pytest.raises(ToolError, match=reason):
            await use("read_file", path=name).run()


async def test_a_document_that_never_ends_is_cut(use, folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(documents, "MAX_CHARS", 100)
    word(folder / "long.docx", "".join(paragraph(f"Paragraph {i}") for i in range(400)))
    text = await use("read_file", path="long.docx").run()
    assert text.endswith("The rest was left out.]") and len(text) < 300


def test_text_is_never_written_into_a_document(use, folder):  # noqa: F811
    word(folder / "plan.docx", paragraph("My plan"))
    with pytest.raises(ToolError, match="broken"):
        use("write_file", path="new.docx", content="x")
    with pytest.raises(ToolError, match="broken"):
        use("edit_file", path="plan.docx", old_text="plan", new_text="x")
