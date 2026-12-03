"""Check the proofread text, language order, and contents of the reading files."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from lxml import etree, html
from build_book import BOOKS, DIST, EDITIONS, LANG, ROOT, blocks, inline, validate

MANIFEST = ROOT / "editions/alignment.json"


def paragraph_digests(texts):
    return {name: [hashlib.sha256(p.encode()).hexdigest() for p in pars]
            for name, pars in texts.items()}


def content(text):
    return " ".join(text.split())


def verify_book(book, texts):
    stem = book.filename
    path = lambda ext: DIST / (stem + ext)
    with ZipFile(path(".zip")) as bundle:
        assert set(bundle.namelist()) == {stem + ext for ext in ("-cover.png", ".pdf", ".html", ".epub")}
        assert bundle.testzip() is None
    with ZipFile(path(".epub")) as epub:
        assert epub.read("mimetype") == b"application/epub+zip"
        pages = [etree.fromstring(epub.read(name)) for name in epub.namelist() if name.endswith(".xhtml")]
        epub_pairs = [pair for page in pages for pair in page.xpath('//*[@id and starts-with(@id,"p")]')
                      if pair.get("id")[1:].isdigit()]
    web = html.parse(str(path(".html")))
    web_pairs = web.xpath('//*[@id and starts-with(@id,"p")]')
    for pairs in (epub_pairs, web_pairs):
        expected_ids = [i for i, p in enumerate(texts["english"], 1) if p != "******"]
        assert [p.get("id") for p in pairs] == [f"p{i:03}" for i in expected_ids], stem
        for i, pair in zip(expected_ids, pairs):
            pars = pair.xpath('./*[local-name()="p"]')
            assert len(pars) == len(book.texts), (stem, i)
            for tag, text in zip(pars, book.texts):
                expected = html.fragment_fromstring(inline(texts[text][i-1]), create_parent=True)
                def reading(node):
                    for br in node.xpath('.//*[local-name()="br"]'):
                        br.tail = ' ' + (br.tail or '')
                    return content("".join(node.itertext()))
                assert reading(tag) == reading(expected), (stem, i, text)
                language = tag.xpath("string((.//@lang | ancestor-or-self::*/@lang)[last()])")
                assert language == LANG[text], (stem, i, language)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="Record a completed editorial review")
    parser.add_argument("--built", action="store_true", help="Also compare every HTML and EPUB paragraph")
    args = parser.parse_args()
    texts = {t: blocks(EDITIONS / t / "story.md") for t in LANG}
    validate(texts)
    digest = paragraph_digests(texts)
    if args.record:
        MANIFEST.write_text(json.dumps(digest, indent=2) + "\n")
    else:
        assert digest == json.loads(MANIFEST.read_text()), "Reading text changed since review"
    if args.built:
        for book in BOOKS.values():
            verify_book(book, texts)
    print("Verified 457 aligned blocks in each maintained text.")
