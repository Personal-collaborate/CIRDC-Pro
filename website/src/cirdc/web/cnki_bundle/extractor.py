"""Conservative, untruncated thesis enrichment from page-addressed evidence.

Missing fields are omitted, so a sparse extraction cannot erase catalog data.
An abstract is complete only when both its heading and keyword terminator exist.
"""
from __future__ import annotations

import re
import unicodedata

PUA = re.compile("[\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd\ufffd]")
REFERENCE_HEADING = re.compile(r"^(?:\d+[.、\s]*)?(?:参\s*考\s*文\s*献|references)\s*$", re.IGNORECASE)
END_SECTION = re.compile(r"^\s*(?:致\s*谢|附\s*录(?:\s*[A-Z一二三\d])?|acknowledg(?:e)?ments|appendix\b|攻读.*期间.*|在学期间.*)\s*$", re.IGNORECASE | re.MULTILINE)
FIRST_CHAPTER = re.compile(r"^(?:第[一二三四五六七八九十\d]+章|1[.、\s])")
DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\"\u4e00-\u9fff]+", re.IGNORECASE)
ARXIV = re.compile(r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)", re.IGNORECASE)


def _clean(text):
    return unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").replace("\r", "\n")


def _html_text(value):
    from lxml import html
    root = html.fragment_fromstring(value, create_parent="div")
    for node in root.xpath(".//script|.//style|.//iframe|.//svg|.//math"):
        node.drop_tree()
    for node in root.iter():
        if node.tag in {"p", "div", "section", "h1", "h2", "h3", "h4", "h5", "h6", "br", "li"}:
            node.tail = "\n" + (node.tail or "")
    return root.text_content()


def _complete_abstract(front, heading, ending):
    pattern = re.compile(r"^[^\S\n]*(?:" + heading + r")[^\S\n]*[:：]?[^\S\n]*\n?(.*?)"
                         r"^[^\S\n]*(?:" + ending + r")[^\S\n]*[:：]?[^\S\n]*([^\n]*)", re.IGNORECASE | re.MULTILINE | re.DOTALL)
    for match in pattern.finditer(front):
        body = match[1].strip()
        # Never upgrade an export preview, replacement glyphs, or a TOC dot leader.
        if len(body) >= 10 and not re.search(r"\.{3}|…|。{3}", body) and not PUA.search(body):
            paragraphs = [re.sub(r"[^\S\n]+", " ", p).strip() for p in re.split(r"\n\s*\n", body)]
            return "\n\n".join(p for p in paragraphs if p), match[2].strip()
    return None, None


def parse_reference(text, order):
    text = re.sub(r"\s+", " ", _clean(text)).strip()
    result = {"order": order, "label": f"[{order}]", "text": text}
    # Structural parsing may fold fullwidth glyphs. Preserve the citation's
    # original text and abstract punctuation in the evidence-facing fields.
    text = unicodedata.normalize("NFKC", text)
    doi = DOI.search(text)
    if doi:
        result["doi"] = doi[0].rstrip(".,;:)]}，。；")
    arxiv = ARXIV.search(text)
    if arxiv:
        result["arxiv_id"] = arxiv[1]
    years = re.findall(r"\b(?:19|20)\d{2}\b", DOI.sub("", ARXIV.sub("", text)))
    if years:
        result["year"] = int(years[-1])
    before_type = re.split(r"\[[JDCMRNPSZ](?:/OL)?\]", text, maxsplit=1, flags=re.IGNORECASE)[0]
    separators = list(re.finditer(r"\.\s+|。\s*", before_type))
    # Initials in 'J. Smith, A. Doe. Title' are not author/title boundaries.
    boundary = next((m for m in separators if len(re.split(r"[\s,，;；]", before_type[:m.start()])[-1]) > 1),
                    separators[0] if separators else None)
    if boundary:
        authors, candidate = before_type[:boundary.start()], before_type[boundary.end():]
        if candidate.strip():
            result["title"] = candidate.strip(" .。")
            result["authors"] = [v.strip() for v in re.split(r"[,，;；]", authors) if v.strip()]
    return result


def _reference_text(pages, toc):
    for index, entry in enumerate(toc):
        if not REFERENCE_HEADING.fullmatch(_clean(entry["title"]).strip()):
            continue
        start = int(entry["page"])
        following = next((v for v in toc[index + 1:] if v["level"] <= entry["level"]), None)
        end = int(following["page"]) if following else len(pages)
        if not 1 <= start <= end <= len(pages):
            raise ValueError("reference_toc_page_out_of_bounds")
        selected = "\n".join(pages[start - 1:end])
        heading = re.search(r"^\s*(?:参考文献|参\s*考\s*文\s*献|references)\s*$", selected, re.IGNORECASE | re.MULTILINE)
        if heading:
            selected = selected[heading.end():]
        if following:
            # The next chapter may share a physical page with the last reference.
            boundary = re.search(r"^\s*" + re.escape(_clean(following["title"]).strip()) + r"\s*$", selected, re.MULTILINE)
            if boundary:
                selected = selected[:boundary.start()]
            elif end > start:
                selected = "\n".join(pages[start - 1:end - 1])
                if heading := re.search(r"^\s*(?:参\s*考\s*文\s*献|references)\s*$", selected, re.IGNORECASE | re.MULTILINE):
                    selected = selected[heading.end():]
        return END_SECTION.split(selected, maxsplit=1)[0]
    tail = "\n".join(pages[max(0, len(pages) * 3 // 4):])
    heading = re.search(r"^\s*(?:参\s*考\s*文\s*献|references)\s*$", tail, re.IGNORECASE | re.MULTILINE)
    return END_SECTION.split(tail[heading.end():], maxsplit=1)[0] if heading else ""


def extract_thesis_enrich_patch(pages=None, *, text=None, html=None, toc=(), native_pages=(),
                               source_format=None, appinfo=None, cnki_id=None, paper_id=None):
    """Return a flat Stage-4 patch; raw prose and extraction diagnostics stay out.

    ``pages`` are physical pages, in order, as strings or ``{text: ...}``.
    Native streams are used only when the probe explicitly marked them complete.
    HN-A COMPRESSTEXT is excluded regardless of what its bytes appear to contain.
    """
    patch = {"enriched_sources": ["fulltext_extract"]}
    if cnki_id is not None:
        patch["cnki_id"] = cnki_id
    if paper_id is not None:
        patch["paper_id"] = paper_id
    if pages is None:
        pages = (text if text is not None else _html_text(html or "")).split("\f")
    page_texts = [_clean(v.get("text", "") if isinstance(v, dict) else v) for v in pages]
    for page in native_pages:
        if source_format == "HN-A" or page.get("source") != "native_glyphs" or page.get("text_state") != "complete":
            continue
        index = page["page"] - 1
        if index < 0:
            raise ValueError("invalid_native_page")
        while len(page_texts) <= index:
            page_texts.append("")
        if not PUA.search(page.get("text", "")) and page.get("text"):
            page_texts[index] = _clean(page["text"])
    first_chapter = next((int(v["page"]) for v in toc if FIRST_CHAPTER.match(_clean(v["title"]))), None)
    front_end = first_chapter - 1 if first_chapter and first_chapter > 1 else min(30, len(page_texts))
    front = "\n".join(page_texts[:front_end])
    abstract, keywords = _complete_abstract(front, r"摘\s*要|中文摘要", r"关\s*键\s*词")
    abstract_en, keywords_en = _complete_abstract(front, r"abstract", r"key\s*words?")
    # MinerU is an alternative complete source, never appended to a partial PDF
    # abstract. Its page-addressed text is passed by the builder when available.
    if abstract:
        patch.update(abstract=abstract, abstract_state="complete")
        if keywords:
            patch["keywords"] = [v.strip(" .。") for v in re.split(r"[;；,，、]", keywords) if v.strip()]
    if abstract_en:
        patch["abstract_en"] = abstract_en
        if keywords_en:
            patch["keywords_en"] = [v.strip(" .") for v in re.split(r"[;；,，]", keywords_en) if v.strip()]
    for key, pattern in {
        "title_en": r"(?:英文题[目名]|英文标题|English\s+Title|Title\s+in\s+English)\s*[:：]\s*([^\n]+)",
        "major": r"(?:学科专业|专业名称|专业)\s*[:：]\s*([^\n]+)",
    }.items():
        match = re.search(pattern, front, re.IGNORECASE)
        if match and not PUA.search(match[1]):
            patch[key] = match[1].strip()
    clc = re.search(r"(?:中图分类号|分类号)\s*[:：]?\s*([^\n]+)", front)
    if clc:
        codes = re.findall(r"(?<![A-Za-z])[A-Z]{1,3}\d+(?:\.\d+)*(?:[-/]\d+)?", unicodedata.normalize("NFKC", clc[1]))
        if codes:
            patch["clc_codes"] = list(dict.fromkeys(codes))
    selected = _reference_text(page_texts, toc)
    matches = list(re.finditer(r"^\s*[\[［]([0-9０-９]{1,4})[\]］]\s*(?=\S)", selected, re.MULTILINE))
    refs = []
    for index, match in enumerate(matches):
        body = selected[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(selected)].strip()
        if body and not PUA.search(body):
            refs.append(parse_reference(body, int(match[1])))
    if not refs and appinfo:
        for i, item in enumerate(appinfo.get("note_items", []), 1):
            fields = item.get("fields", {})
            body = fields.get("text") or item.get("text", "")
            if body and not PUA.search(body):
                ref = parse_reference(body, i)
                for key in ("title", "doi", "arxiv_id"):
                    if fields.get(key):
                        ref[key] = fields[key]
                refs.append(ref)
        if refs:
            has_text = bool(set(patch) - {"cnki_id", "paper_id", "enriched_sources"})
            patch["enriched_sources"] = (["fulltext_extract"] if has_text else []) + ["c8_appinfo"]
    if refs:
        if len({v["order"] for v in refs}) != len(refs):
            raise ValueError("duplicate_reference_order")
        patch["references"] = refs
    return patch
