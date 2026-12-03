"""Build the Joyce reading editions from paragraph-aligned Markdown."""
import argparse
import base64
import html
import io
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import qrcode
from PIL import Image, ImageDraw, ImageFont
from weasyprint import CSS as PrintStylesheet, HTML

ROOT = Path(__file__).resolve().parents[1]
EDITIONS = ROOT / "editions"
DIST = ROOT / "dist"
RELEASE = "https://github.com/jollyjinx/james-joyce-the-dead-die-toten/releases/latest"
SOURCE = "https://en.wikisource.org/wiki/Dubliners/The_Dead"
CSS = ROOT / "assets/styles/book.css"
PRINT_CSS = CSS.with_name("print.css")
ART = ROOT / "assets/covers/dublin-binding-template.png"
LANG = {"modern-german": "de", "easy-german": "de", "english": "en", "easy-english": "en"}
TITLE = {"en": "The Dead", "de": "Die Toten"}


@dataclass(frozen=True)
class Edition:
    texts: tuple[str, ...]
    label: str
    filename: str


def load_books():
    books = {}
    for path in sorted(EDITIONS.glob("*/edition.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        book = Edition(tuple(entry["texts"]), entry["label"], entry["filename"])
        books[entry["target"]] = book
    return books


BOOKS = load_books()


def blocks(path):
    return re.split(r"\n[ \t]*\n", path.read_text(encoding="utf-8").strip())


def inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+?)\*", r"<em>\1</em>", text)
    return "<br/>".join(line.rstrip() for line in text.splitlines())


def aligned(rows, languages, *, story=False, glossary_links=None):
    sections = []
    for n, pair in enumerate(zip(*rows, strict=True), 1):
        if all(s.strip() == "******" for s in pair):
            sections.append('<p class="break" role="separator">⁕　⁕　⁕</p>')
            continue
        parts = [f'<p><span lang="{lang}">{inline(s)}</span></p>' for s, lang in zip(pair, languages, strict=True)]
        marker = f' id="p{n:03}"' if story else ""
        kind = ' class="pair"' if len(parts) == 2 else ""
        section = f"<div{marker}{kind}>" + "".join(parts) + "</div>"
        if glossary_links and n in glossary_links:
            number, term = glossary_links[n]
            label = "Glossar" if languages[0] == "de" else "Glossary"
            section += f'<aside class="note"><a href="#gloss-{number}">{label} · {html.escape(term)}</a></aside>'
        sections.append(section)
    return "\n".join(sections)


def annotate_story(texts, notes):
    primary = next(iter(texts))
    paragraphs = texts[primary].copy()
    for number, note in enumerate(notes, 1):
        index = note["paragraph"] - 1
        anchor = note["anchors"][primary]
        if index < 0 or index >= len(paragraphs) or paragraphs[index].count(anchor) != 1:
            raise ValueError(f"{primary}: ambiguous or missing note anchor {anchor!r}")
        paragraphs[index] = paragraphs[index].replace(anchor, f"{anchor}@@note-{number}@@")
    return {**texts, primary: paragraphs}


def render_notes(body, notes, languages, output):
    entries = []
    for number, note in enumerate(notes, 1):
        marker = f"@@note-{number}@@"
        if body.count(marker) != 1:
            raise ValueError(f"Expected one reference for historical note {number}")
        url = html.escape(note["url"], quote=True)
        label = html.escape(note["source"])
        source = f'<a href="{url}">{label}</a>'
        parts = [f'<span lang="{lang}">{html.escape(note[lang])}</span>' for lang in languages]
        explanation = "<br/>".join(parts) + " " + source
        if output == "markdown":
            call = f"[^{number}]"
            paragraphs = " ".join(note[lang] for lang in languages)
            entries.append(f"[^{number}]: {paragraphs} [{note['source']}]({note['url']})")
        elif output == "pdf":
            call = (f'<span id="print-ref-{number}"><span class="print-note">'
                    f'<span id="print-note-{number}">{explanation}</span></span></span>')
        else:
            call = (f'<a id="ref-{number}" href="#note-{number}" role="doc-noteref" '
                    f'epub:type="noteref"><sup>{number}</sup></a>')
            back = f' <a href="#ref-{number}" role="doc-backlink">↩</a>' if output == "html" else ""
            prefix = f"{number}. " if output == "html" else ""
            entries.append(f'<aside id="note-{number}" epub:type="footnote" role="doc-footnote">'
                           f'<p>{prefix}{explanation}{back}</p></aside>')
        body = body.replace(marker, call)
    if output == "markdown":
        return body + "\n\n" + "\n\n".join(entries) + "\n"
    section = "".join(entries)
    if output == "html":
        heading = " / ".join("Anmerkungen" if lang == "de" else "Notes" for lang in languages)
        section = f'<section class="historical-notes"><h2>{heading}</h2>{section}</section>'
    return body.replace("<footer>", section + "<footer>", 1)


def write_print_book(markup, path, notes):
    # A following paragraph's widow/orphan rules can displace an earlier footnote.
    # Retry only the affected paragraphs, in reading order, when this happens.
    book = HTML(string=markup)
    rules = []
    for _ in range(len(notes) + 1):
        document = book.render(stylesheets=[PrintStylesheet(string="\n".join(rules))])
        pages = {anchor: page_no for page_no, page in enumerate(document.pages)
                 for anchor in page.anchors}
        for number, note in enumerate(notes, 1):
            if pages[f"print-ref-{number}"] != pages[f"print-note-{number}"]:
                rule = f'#p{note["paragraph"]:03} {{ break-before: page; }}'
                if rule in rules:
                    raise ValueError(f"Unable to keep footnote {number} with its reference in {path.name}")
                rules.append(rule)
                break
        else:
            document.write_pdf(path)
            return
    raise ValueError(f"Could not paginate footnotes in {path.name}")


def data_png(data):
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def resolve_book_version(explicit_version=None):
    version = explicit_version or os.environ.get("BOOK_VERSION")
    if version is None:
        version = subprocess.check_output(
            ["git", "show", "-s", "--format=%cd", "--date=format:%Y.%m.%d.%H%M%S", "HEAD"],
            cwd=ROOT, text=True,
        ).strip()
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]{6}", version):
        raise ValueError("Book version must use YYYY.MM.DD.HHMMSS")
    datetime.strptime(version, "%Y.%m.%d.%H%M%S")
    return version


def make_cover(out, titles, label, version):
    with Image.open(ART) as original:
        cover = original.convert("RGB")
    draw = ImageDraw.Draw(cover)
    font_dirs = [Path("/System/Library/Fonts/Supplemental"), Path("/usr/share/fonts/truetype/dejavu")]
    def line(value, height, size, width, italic=False):
        names = ("Georgia Italic.ttf", "DejaVuSerif-Italic.ttf") if italic else ("Georgia.ttf", "DejaVuSerif.ttf")
        path = next(p / name for p, name in zip(font_dirs, names) if (p / name).exists())
        font = ImageFont.truetype(str(path), size)
        while draw.textlength(value, font=font) > width:
            size -= 1
            font = ImageFont.truetype(str(path), size)
        draw.text((512, height), value, font=font, anchor="mm", fill="#edc775")
    line("JAMES JOYCE", 312, 34, 377)
    for n, title in enumerate(titles):
        line(title.upper(), 470 + (n - (len(titles) - 1) / 2) * 92, 82, 504)
    draw.line((435, 601, 589, 601), fill="#a77c43", width=2)
    line(label.upper(), 661, 31, 438, True)
    line(f"VERSION {version}", 753, 18, 296)
    cover.save(out)


def validate(texts):
    original = blocks(EDITIONS / "english/story.md")
    if len(original) != 457 or [i for i, p in enumerate(original, 1) if p == "******"] != [98, 270]:
        raise ValueError("Unexpected English source structure")
    for edition, paragraphs in texts.items():
        if len(paragraphs) != len(original):
            raise ValueError(f"{edition}: expected 457 blocks, found {len(paragraphs)}")
        for i, (src, dest) in enumerate(zip(original, paragraphs), 1):
            if (src == "******") != (dest == "******") or not dest.strip():
                raise ValueError(f"{edition}: invalid block {i}")


def build(book, version):
    texts = {t: blocks(EDITIONS / t / "story.md") for t in book.texts}
    validate(texts)
    notes = json.loads((ROOT / "shared/historical-notes.json").read_text(encoding="utf-8"))
    texts = annotate_story(texts, notes)
    langs = [LANG[t] for t in book.texts]
    titles = [TITLE[l] for l in langs]
    title = " / ".join(titles)
    de = langs[0] == "de"
    easy = book.texts[0].startswith("easy-")
    stem = book.filename
    def out(suffix):
        return DIST / (stem + suffix)
    cover = out("-cover.png")
    make_cover(cover, titles, book.label, version)
    qr = io.BytesIO()
    qrcode.make(RELEASE).save(qr, format="PNG")
    link_label = "Kostenlose Ausgaben herunterladen" if de else "Download the free editions"
    download = f'<p class="download"><a href="{RELEASE}"><img alt="QR code" src="{data_png(qr.getvalue())}"/>{link_label}</a></p>'
    intro = [blocks(EDITIONS / text / "introduction.md") if easy else blocks(ROOT / "shared/introductions" / (lang + ".md"))
             for text, lang in zip(book.texts, langs)]
    intro_heading = " / ".join("Vor der Lektüre" if l == "de" else "Before you read" for l in langs)
    opening = f'<h1 id="edition-title">{title}</h1><p class="byline">JAMES JOYCE</p><p>{book.label}</p>{download}'
    body = opening + f'<h2>{intro_heading}</h2>' + aligned(intro, langs)
    glossary = blocks(EDITIONS / book.texts[0] / "glossary.md") if easy else []
    links = {}
    for number, (paragraph, item) in enumerate(zip((6, 102, 186, 112, 342), glossary), 1):
        links[paragraph] = (number, item.split("**")[1].rstrip("."))
    body += f'<h2 id="story" class="story-heading">{title}</h2>' + aligned(list(texts.values()), langs, story=True, glossary_links=links)
    if easy:
        body += '<h2 class="back-heading">' + ("Glossar" if de else "Glossary") + "</h2>"
        body += "".join(f'<div id="gloss-{i}"><p>{inline(item)}</p></div>' for i, item in enumerate(glossary, 1))
    credit = ("Englische Textgrundlage" if de else "English source text") + f' · <a href="{SOURCE}">Wikisource, <em>Dubliners</em> (1917)</a>.'
    body += f'<footer><p>{credit}</p>{download}</footer>'
    manuscript = [f"# {title}", "James Joyce", book.label, f"## {intro_heading}"]
    for group in zip(*intro, strict=True):
        manuscript.extend(group)
    manuscript.append(f"## {title}")
    for group in zip(*texts.values(), strict=True):
        manuscript.extend(group[:1] if group[0] == "******" else group)
    if glossary:
        manuscript.extend(["## " + ("Glossar" if de else "Glossary"), *glossary])
    manuscript.append(f"[Wikisource · Dubliners (1917)]({SOURCE})")
    out(".md").write_text(render_notes("\n\n".join(manuscript), notes, langs, "markdown"), encoding="utf-8")
    cover_tag = f'<img class="cover" alt="{title}" src="{data_png(cover.read_bytes())}"/>'
    def document(content):
        return f'<!doctype html><html lang="{langs[0]}" xmlns:epub="http://www.idpf.org/2007/ops"><head><meta charset="utf-8"><title>{title}</title><meta name="author" content="James Joyce"><meta name="version" content="{version}"><style>{CSS.read_text()}{PRINT_CSS.read_text()}</style></head><body>{content}</body></html>'
    page = document(cover_tag + render_notes(body, notes, langs, "html"))
    out(".html").write_text(page, encoding="utf-8")
    write_print_book(document(cover_tag + render_notes(body, notes, langs, "pdf")), out(".pdf"), notes)
    subprocess.run(["pandoc", "-f", "html+epub_html_exts", "-t", "epub3", "--epub-cover-image", str(cover),
                    "--css", str(CSS), "-M", "title=" + title, "-M", "author=James Joyce",
                    "-M", "version=" + version, "-M", "lang=" + langs[0], "-M", "subtitle=" + book.label, "--epub-title-page=false",
                    "-o", str(out(".epub"))], input=document(render_notes(body, notes, langs, "epub")), text=True, check=True)
    with ZipFile(out(".zip"), "w", ZIP_DEFLATED) as bundle:
        for path in (cover, out(".pdf"), out(".html"), out(".epub")):
            bundle.write(path, path.name)
    print(stem, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=["all", *BOOKS], default="all", nargs="?")
    parser.add_argument("--version", help="YYYY.MM.DD.HHMMSS; defaults to BOOK_VERSION or the commit timestamp")
    args = parser.parse_args()
    version = resolve_book_version(args.version)
    DIST.mkdir(exist_ok=True)
    for book in BOOKS.values() if args.edition == "all" else [BOOKS[args.edition]]:
        build(book, version)
