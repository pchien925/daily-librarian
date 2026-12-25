"""Turn a Zendesk article into clean, deterministic Markdown."""
import re
from collections import Counter

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

from scraper import BASE_URL

HEADING = re.compile(r"^h[1-6]$")
RELATED = re.compile(r"related articles?:?", re.I)
FENCE = re.compile(r"^[> \t]*(?:(?:[-*+]|\d+\.)[ \t]+)?```")
PROMO = re.compile(
    r"OptiSigns is (?:the|a) leader in \[digital signage software\s*\]\([^)]*\)\s*\.[ \t]*"
)


class Converter(MarkdownConverter):
    def escape(self, text, parent_tags):
        # Keep text such as <your tenant> visible instead of becoming an HTML tag.
        return super().escape(text, parent_tags).replace("<", "\\<")

    def convert_img(self, el, text, parent_tags):
        # The default drops some images inside tables and headings.
        alt = (el.get("alt") or "").replace("\n", " ").strip()
        return f"![{alt}]({el.get('src') or ''})"


def file_name(article):
    """<id>-<slug>.md, taken from the article URL."""
    return re.sub(r"[^\w.-]", "", article["html_url"].rsplit("/", 1)[1]) + ".md"


def to_markdown(article):
    html = re.sub(r"&nbsp;|&#160;|\xa0", " ", article["body"] or "")
    soup = BeautifulSoup(html, "lxml")
    _remove_related(soup)
    _fix_code_blocks(soup)
    _fix_embeds(soup)
    _fix_callouts(soup)
    _fix_bold(soup)
    _fix_headings(soup)
    _fix_images(soup)
    _fix_links(soup, article["title"])
    body = Converter(heading_style="ATX", table_infer_header=True).convert_soup(soup)
    body = _tidy(PROMO.sub("", body))
    return f"# {article['title'].strip()}\n\nArticle URL: {article['html_url']}\n\n{body}\n"


def _remove_related(soup):
    """Drop the "Related Articles" link list: it is navigation, not content.

    Only the divider, heading and list go, because real content can follow them.
    """
    for heading in soup.find_all(HEADING):
        if not RELATED.fullmatch(heading.get_text(" ", strip=True)):
            continue
        section = [heading]
        for sibling in heading.find_next_siblings(limit=2):  # maybe one line of intro
            section.append(sibling)
            if sibling.name != "p":
                break
        if section[-1].name != "ul" or not section[-1].find("a"):
            continue
        before = heading.find_previous_sibling()
        if before and before.name == "p" and not before.get_text(strip=True):
            before = before.find_previous_sibling()
        if before and before.name == "hr":
            section.append(before)
        for el in section:
            el.decompose()


def _fix_code_blocks(soup):
    for pre in soup.find_all("pre"):
        for br in pre.find_all("br"):
            br.replace_with("\n")
        pre.string = pre.get_text()


def _fix_embeds(soup):
    """iframes and videos would vanish, so replace them with links."""
    for el in soup.find_all(["iframe", "video"]):
        source = el.find("source")
        src = el.get("src") or (source.get("src") if source else "") or ""
        link = soup.new_tag("a", href=src)
        link.string = el.get("title") or ("Video" if el.name == "video" else "Embedded content")
        block = soup.new_tag("div")
        block.append(link)
        el.replace_with(block)


def _fix_callouts(soup):
    """Single-column tables are NOTE/TIP boxes, not data."""
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if rows and all(len(row.find_all(["td", "th"])) == 1 for row in rows):
            quote = soup.new_tag("blockquote")
            for cell in table.find_all(["td", "th"]):
                block = soup.new_tag("div")
                block.extend(list(cell.contents))
                quote.append(block)
            table.replace_with(quote)


def _fix_bold(soup):
    """Drop empty bold/italic tags and join adjacent ones, which break rendering."""
    for el in soup.find_all(["b", "i"]):
        el.name = {"b": "strong", "i": "em"}[el.name]
    tags = ["strong", "em"]
    for el in soup.find_all(tags):
        if el.find_parent(el.name) or not (el.get_text(strip=True) or el.find("img")):
            el.unwrap()
    soup.smooth()
    for el in soup.find_all(tags):
        if el.parent is None:
            continue
        while getattr(el.next_sibling, "name", None) == el.name:
            following = el.next_sibling.extract()
            el.extend(list(following.contents))


def _fix_headings(soup):
    for heading in soup.find_all(HEADING):
        if not heading.get_text(strip=True) or heading.find_parent("table"):
            heading.name = "p"
        elif heading.name == "h1":  # the title is the only H1
            heading.name = "h2"


def _fix_images(soup):
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if src.startswith("/") and not src.startswith("//"):
            src = BASE_URL + src
        img["src"] = src.replace(" ", "%20")


def _fix_links(soup, title):
    anchors = _anchor_slugs(soup, title)
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if href.startswith("#"):
            slug = anchors.get(href[1:])
            href = f"#{slug}" if slug else ""
        elif href.startswith("//"):
            href = "https:" + href
        elif not re.match(r"[a-z][a-z0-9+.-]*:|/", href, re.I):  # typos in the source
            if "@" in href:
                href = "mailto:" + href
            elif re.match(r"[\w-]+(\.[\w-]+)+(/|$)", href):
                href = "https://" + href
            else:
                href = ""
        if href:
            link["href"] = href.replace(" ", "%20")
        else:
            link.unwrap()  # dead in the source: keep the text only


def _anchor_slugs(soup, title):
    """Map every named anchor to the GitHub-style slug of its heading."""
    seen, slugs = Counter(), {}

    def slug_for(text):
        slug = re.sub(r"[^\w\- ]", "", " ".join(text.split()).lower()).replace(" ", "-")
        seen[slug] += 1
        return slug if seen[slug] == 1 else f"{slug}-{seen[slug] - 1}"

    slug_for(title)
    headings = {id(h): slug_for(h.get_text()) for h in soup.find_all(HEADING)}
    for target in soup.find_all(lambda t: t.get("id") or (t.name == "a" and t.get("name"))):
        heading = (
            target if HEADING.match(target.name)
            else target.find_parent(HEADING) or target.find_next(HEADING)
        )
        if heading:
            for name in filter(None, (target.get("id"), target.get("name"))):
                slugs.setdefault(name, headings[id(heading)])
    return slugs


def _tidy(markdown):
    """Trim extra whitespace outside code blocks, keeping hard line breaks."""
    out, in_code = [], False
    for line in markdown.split("\n"):
        if FENCE.match(line):
            in_code = not in_code
        elif not in_code:
            text = line.rstrip()
            # Bold tags split by another tag leave "****" behind, which shows as text.
            text = re.sub(r"(?<=\w)\*{4}(?=[\w:.,])", "", text)
            if not text and (not out or not out[-1].strip()):
                continue
            line = text + "  " if text.strip("> ") and line.endswith("  ") else text
        out.append(line)
    # A hard break before a blank line does nothing.
    for i, line in enumerate(out):
        if line.endswith("  ") and (i + 1 == len(out) or not out[i + 1].strip("> ")):
            out[i] = line.rstrip()
    return "\n".join(out).strip()
