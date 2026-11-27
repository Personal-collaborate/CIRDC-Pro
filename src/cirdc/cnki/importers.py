"""Multi-format parsers for CNKI master's and doctoral dissertation exports.

Supports RefWorks (.txt), EndNote (.enw), NoteFirst (.xml), RIS (.ris), CSV/TSV, and JSONL.
XML parsing disables DTD/external entities and network access.
"""
import csv
import hashlib
import io
import json
import re
from pathlib import Path

from lxml import etree

SUPPORTED_FORMATS = ('auto', 'refworks', 'endnote', 'notefirst', 'ris', 'csv', 'jsonl')

CSV_ALIASES = {
    'cnki_id': ('cnki_id', 'id', '编号', '唯一标识'),
    'db_code': ('db_code', 'dbcode', '库代码', '数据库代码', 'srcdatabase'),
    'issue_code': ('issue_code', 'issue', '期号'),
    'kns_filename': ('kns_filename',),
    'filename': ('filename', 'file_name', '文件名', '文献标识'),
    'degree': ('degree', 'degree_level', '学位', '学位级别', '文献类型', 'type'),
    'title': ('title', '题名', '标题', '篇名', '中文题名', '论文题目'),
    'title_en': ('title_en', 'english_title', '英文题名', '英文标题'),
    'author': ('author', 'authors', '作者', '学位论文作者'),
    'advisors': ('advisors', 'advisor', '导师', '指导教师', '第一导师'),
    'institution': ('institution', 'school', 'university', '学位授予单位', '授予单位', '单位', '来源', '机构'),
    'unit_code': ('unit_code', '单位代码'),
    'major': ('major', 'discipline', '专业', '学科专业', '学科'),
    'degree_year': ('degree_year', 'year', '年份', '学位年度', '年度', '出版年', '发表时间'),
    'clc_codes': ('clc_codes', 'clc', '分类号', '中图分类号'),
    'keywords': ('keywords', 'keyword', '关键词', '中文关键词'),
    'keywords_en': ('keywords_en', '英文关键词'),
    'abstract': ('abstract', '摘要', '中文摘要'),
    'abstract_en': ('abstract_en', '英文摘要'),
    'doi': ('doi', 'DOI'),
    'cnki_url': ('cnki_url', 'url', 'link', '链接', '网址', '原文链接'),
    'fund': ('fund', '基金', '资助基金'),
    'pages': ('pages', '页数', '页码'),
    'source_database': ('source_database', '数据库', '来源库'),
}


def _record_hash(payload):
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def detect_format(path, text):
    suffix = Path(path).suffix.lower()
    head = text.lstrip('\ufeff').lstrip()[:600]
    if suffix == '.jsonl' or suffix == '.ndjson':
        return 'jsonl'
    if suffix == '.xml' or head.startswith('<?xml') or head.startswith('<Bibliographies'):
        return 'notefirst'
    if suffix == '.enw' or re.search(r'^%0\s+', head, re.M):
        return 'endnote'
    if suffix == '.ris' or re.search(r'^TY\s{1,2}-\s+', head, re.M):
        return 'ris'
    if suffix in ('.csv', '.tsv'):
        return 'csv'
    if re.search(r'^RT\s+', head, re.M) or re.search(r'^T1\s+', head, re.M):
        return 'refworks'
    if head.startswith('{'):
        return 'jsonl'
    raise ValueError('Unable to detect CNKI export format; pass --format explicitly')


def parse_refworks(text, ref_prefix):
    """Parse CNKI RefWorks .txt export (RT / SR / A1 / A3 / PB / T1 / CL / YR / K1 / AB / LK / DO)."""
    blocks = []
    current = []
    for raw_line in text.lstrip('\ufeff').splitlines():
        line = raw_line.strip()
        if re.match(r'^RT\s+', line) and current:
            blocks.append(current)
            current = [line]
        elif line:
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    for idx, lines in enumerate(blocks, 1):
        fields = {}
        last_tag = None
        for line in lines:
            # Real CNKI RefWorks exports sometimes omit the space after A1 (e.g. "A1戴锋").
            match = re.match(r'^([A-Z][A-Z0-9]{1,2})\s+(.*)$', line) or re.match(r'^(A1)([^\sA-Za-z0-9].*)$', line)
            if match:
                last_tag = match.group(1)
                fields.setdefault(last_tag, []).append(match.group(2).strip())
            elif last_tag:
                fields[last_tag][-1] = (fields[last_tag][-1] + ' ' + line).strip()
        if not fields.get('T1') and not fields.get('TI'):
            continue
        raw_blob = '\n'.join(lines)
        advisors = list(fields.get('A2', [])) + list(fields.get('A3', [])) + list(fields.get('ED', []))
        notes = ' '.join(fields.get('NO', []) + fields.get('FD', []))
        if not advisors:
            m = re.search(r'导师[:：]\s*([^;；。\n]+)', notes)
            if m:
                advisors.append(m.group(1).strip())
        institution = (fields.get('PB') or fields.get('AD') or fields.get('JF') or [''])[0]
        # Real CNKI dissertation RefWorks puts degree level ("博士"/"硕士") in CL.
        cl_values = fields.get('CL', [])
        degree_from_cl = ''
        clc_only = []
        for val in cl_values:
            if any(tok in val.lower() for tok in ('博士', '硕士', 'doctor', 'master', 'phd')):
                degree_from_cl = degree_from_cl or val
            else:
                clc_only.append(val)
        degree = (fields.get('M3') or ([degree_from_cl] if degree_from_cl else []) or fields.get('RT') or [''])[0]
        major = (fields.get('M1') or fields.get('T2') or [''])[0]
        if not major:
            m = re.search(r'专业[:：]\s*([^;；。\n]+)', notes)
            if m:
                major = m.group(1).strip()
        raw_lang = (fields.get('LA') or [''])[0].strip(' ;；')
        language = 'zh' if '中文' in raw_lang else ('en' if '英' in raw_lang or raw_lang.lower().startswith('en') else raw_lang or None)
        record = {
            'title': ' '.join(fields.get('T1') or fields.get('TI') or []),
            'title_en': ' '.join(fields.get('T2', [])) if fields.get('M1') else None,
            'author': '; '.join(fields.get('A1', [])),
            'advisors': advisors,
            'institution': institution,
            'major': major,
            'degree': degree,
            'degree_year': (fields.get('YR') or fields.get('PY') or [''])[0],
            'issue_code': (fields.get('IS') or [''])[0],
            'clc_codes': '; '.join(clc_only),
            'keywords': '; '.join(fields.get('K1', []) + fields.get('KW', [])),
            'abstract': ' '.join(fields.get('AB', [])),
            'doi': (fields.get('DO') or [''])[0],
            'cnki_url': (fields.get('LK') or fields.get('UL') or [''])[0],
            'source_database': (fields.get('DS') or fields.get('DB') or ['CNKI'])[0],
            'pages': (fields.get('SP') or [''])[0],
            'language': language,
        }
        yield record, f'{ref_prefix}#record={idx}', _record_hash(raw_blob), 'refworks'


def parse_endnote(text, ref_prefix):
    """Parse CNKI EndNote .enw export (%0 / %T / %A / %I / %D / %K / %X / %U / %9 / %+)."""
    blocks = []
    current = []
    for line in text.lstrip('\ufeff').splitlines():
        if line.startswith('%0 ') and current:
            blocks.append(current)
            current = [line]
        elif line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    for idx, lines in enumerate(blocks, 1):
        fields = {}
        last_tag = None
        for line in lines:
            match = re.match(r'^%([A-Za-z0-9+?!@#*&])\s+(.*)$', line)
            if match:
                last_tag = match.group(1)
                fields.setdefault(last_tag, []).append(match.group(2).strip())
            elif last_tag:
                fields[last_tag][-1] = (fields[last_tag][-1] + ' ' + line.strip()).strip()
        if not fields.get('T'):
            continue
        raw_blob = '\n'.join(lines)
        record = {
            'title': ' '.join(fields.get('T', [])),
            'author': '; '.join(fields.get('A', [])),
            'advisors': fields.get('E', []) + fields.get('+', []),
            'institution': (fields.get('I') or fields.get('J') or [''])[0],
            'major': (fields.get('B') or [''])[0],
            'degree': (fields.get('9') or fields.get('0') or [''])[0],
            'degree_year': (fields.get('D') or [''])[0],
            'keywords': '; '.join(fields.get('K', [])),
            'abstract': ' '.join(fields.get('X', [])),
            'doi': (fields.get('R') or [''])[0],
            'cnki_url': (fields.get('U') or [''])[0],
            'clc_codes': '; '.join(fields.get('L', [])),
            'source_database': (fields.get('W') or ['CNKI'])[0],
        }
        yield record, f'{ref_prefix}#record={idx}', _record_hash(raw_blob), 'endnote'


def parse_ris(text, ref_prefix):
    """Parse RIS .ris dissertation export."""
    blocks = []
    current = []
    for line in text.lstrip('\ufeff').splitlines():
        if re.match(r'^TY\s{1,2}-', line) and current:
            blocks.append(current)
            current = [line]
        elif re.match(r'^ER\s{1,2}-', line):
            if current:
                current.append(line)
                blocks.append(current)
                current = []
        elif line.strip():
            current.append(line)
    if current:
        blocks.append(current)

    for idx, lines in enumerate(blocks, 1):
        fields = {}
        last_tag = None
        for line in lines:
            match = re.match(r'^([A-Z][A-Z0-9])\s{1,2}-\s*(.*)$', line)
            if match:
                last_tag = match.group(1)
                if last_tag != 'ER':
                    fields.setdefault(last_tag, []).append(match.group(2).strip())
            elif last_tag:
                fields[last_tag][-1] = (fields[last_tag][-1] + ' ' + line.strip()).strip()
        if not fields.get('TI') and not fields.get('T1'):
            continue
        raw_blob = '\n'.join(lines)
        record = {
            'title': ' '.join(fields.get('TI') or fields.get('T1') or []),
            'author': '; '.join(fields.get('AU') or fields.get('A1') or []),
            'advisors': fields.get('A2', []) + fields.get('ED', []),
            'institution': (fields.get('PB') or fields.get('AD') or [''])[0],
            'major': (fields.get('T2') or fields.get('M1') or [''])[0],
            'degree': (fields.get('M3') or fields.get('TY') or [''])[0],
            'degree_year': (fields.get('PY') or fields.get('Y1') or [''])[0],
            'keywords': '; '.join(fields.get('KW', [])),
            'abstract': ' '.join(fields.get('AB') or fields.get('N2') or []),
            'doi': (fields.get('DO') or [''])[0],
            'cnki_url': (fields.get('UR') or [''])[0],
            'source_database': (fields.get('DB') or ['CNKI'])[0],
        }
        yield record, f'{ref_prefix}#record={idx}', _record_hash(raw_blob), 'ris'


def parse_notefirst(text, ref_prefix):
    """Parse CNKI NoteFirst XML export with hardened XML parser (no DTD/entities/network)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
    root = etree.fromstring(text.lstrip('\ufeff').encode('utf-8'), parser=parser)
    nodes = root.xpath('.//Bibliography')
    for idx, node in enumerate(nodes, 1):
        def first(expr):
            vals = [v.strip() for v in node.xpath(expr) if v and v.strip()]
            return vals[0] if vals else ''

        def many(expr):
            return [v.strip() for v in node.xpath(expr) if v and v.strip()]

        titles_zh = many(".//PrimaryTitle/Title[@Lang='zh-CHS']/text()") or many('.//PrimaryTitle/Title/text()')
        titles_en = many(".//PrimaryTitle/Title[@Lang='en']/text()")
        if not titles_zh and not titles_en:
            continue
        abstracts_zh = many(".//Abstracts/Abstract[@Lang='zh-CHS']/text()") or many('.//Abstracts/Abstract/text()')
        abstracts_en = many(".//Abstracts/Abstract[@Lang='en']/text()")
        keywords_zh = many(".//Keywords/Keyword[@Lang='zh-CHS']/text()") or many('.//Keywords/Keyword/text()')
        keywords_en = many(".//Keywords/Keyword[@Lang='en']/text()")
        raw_blob = etree.tostring(node, encoding='unicode')
        record = {
            'title': titles_zh[0] if titles_zh else titles_en[0],
            'title_en': titles_en[0] if titles_en else None,
            'author': '; '.join(many('.//Authors/Info/FullName/text()') or many('.//Author/Name/text()')),
            'advisors': many('.//Advisors/Info/FullName/text()') or many('.//Tutor/text()'),
            'institution': first('.//Publisher/text()') or first('.//DegreeGrantor/text()') or first('.//Organization/text()'),
            'major': first('.//Major/text()') or first('.//Subject/text()'),
            'degree': first('.//Degree/text()') or first('.//Type/text()'),
            'degree_year': first('.//Year/text()') or first('.//PublishYear/text()'),
            'clc_codes': '; '.join(many('.//ClassCode/text()') or many('.//CLC/text()')),
            'keywords': keywords_zh,
            'keywords_en': keywords_en,
            'abstract': ' '.join(abstracts_zh),
            'abstract_en': ' '.join(abstracts_en),
            'doi': first('.//DOI/text()'),
            'cnki_url': first('.//Url/text()') or first('.//URL/text()'),
            'source_database': first('.//DatabaseProvider/text()') or 'CNKI',
        }
        yield record, f'{ref_prefix}#record={idx}', _record_hash(raw_blob), 'notefirst'


def parse_csv(text, ref_prefix):
    """Parse CSV/TSV dissertation tables with Chinese or English headers."""
    cleaned = text.lstrip('\ufeff')
    if not cleaned.strip():
        return
    delimiter = '\t' if '\t' in cleaned.splitlines()[0] and ',' not in cleaned.splitlines()[0] else ','
    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delimiter)
    if not reader.fieldnames:
        return
    lookup = {}
    for canonical, aliases in CSV_ALIASES.items():
        for alias in aliases:
            lookup[alias.lower()] = canonical
    header_map = {}
    for col in reader.fieldnames:
        key = (col or '').strip().lower()
        if key in lookup:
            header_map[col] = lookup[key]
    for idx, row in enumerate(reader, 1):
        record = {}
        for col, canonical in header_map.items():
            val = (row.get(col) or '').strip()
            if val and not record.get(canonical):
                record[canonical] = val
        if not record.get('title') and not record.get('title_en'):
            continue
        raw_blob = json.dumps(row, ensure_ascii=False, sort_keys=True)
        yield record, f'{ref_prefix}#row={idx}', _record_hash(raw_blob), 'csv'


def parse_jsonl(text, ref_prefix):
    """Parse newline-delimited JSON dissertation records."""
    for idx, line in enumerate(text.lstrip('\ufeff').splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f'JSONL line {idx} must be a JSON object')
        yield obj, f'{ref_prefix}#line={idx}', _record_hash(stripped), 'jsonl'


PARSERS = {
    'refworks': parse_refworks,
    'endnote': parse_endnote,
    'notefirst': parse_notefirst,
    'ris': parse_ris,
    'csv': parse_csv,
    'jsonl': parse_jsonl,
}


def iter_records(path, fmt='auto', *, ref_prefix=None, payload=None):
    """Read a CNKI export file and yield (raw_dict, raw_ref, raw_hash, detected_source)."""
    path = Path(path)
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(f'Unsupported CNKI import format: {fmt}')
    raw_bytes = path.read_bytes() if payload is None else payload
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f'Could not decode {path.name} as UTF-8 or GB18030')
    chosen = detect_format(path, text) if fmt == 'auto' else fmt
    yield from PARSERS[chosen](text, ref_prefix or path.name)
