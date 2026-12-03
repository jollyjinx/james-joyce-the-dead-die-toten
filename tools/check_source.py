from pathlib import Path
import argparse
import re
from lxml import html
parser = argparse.ArgumentParser(description="Compare saved Wikisource HTML with the checked-in transcription.")
parser.add_argument("html_file")
args = parser.parse_args()
tree = html.parse(args.html_file)
body, = tree.xpath('//div[contains(@class,"prp-pages-output")]')
for tag in body.xpath('.//style|.//*[contains(concat(" ",normalize-space(@class)," ")," pagenum ")]'):
    tag.drop_tree()
for tag in body.xpath('.//i|.//em'):
    tag.text = '*' + (tag.text or '')
    if len(tag):
        tag[-1].tail = (tag[-1].tail or '') + '*'
    else:
        tag.text += '*'
for tag in body.xpath('.//br'):
    tag.tail = '\n' + (tag.tail or '')
paragraphs = []
for p in body.xpath('.//p'):
    raw = p.text_content().replace('\u200b','')
    if p.xpath('ancestor::div[contains(@class,"poem")]'):
        value = '  \n'.join(re.sub(r'\s+',' ',line).strip() for line in raw.splitlines() if line.strip())
    else:
        value = re.sub(r'\s+',' ',raw).strip()
    if value and value not in {'THE DEAD', 'the end'}:
        paragraphs.append(value)
target = Path(__file__).resolve().parents[1] / "editions/english/story.md"
if "\n\n".join(paragraphs) + "\n" != target.read_text(encoding="utf-8"):
    raise SystemExit("Transcription differs from the HTML supplied")
print(f"Verified {len(paragraphs)} blocks against the Wikisource transcription.")
