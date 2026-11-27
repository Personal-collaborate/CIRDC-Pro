"""Durable shard snapshots, immutable source evidence and interval coverage."""
import hashlib
import json
import math
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .importers import iter_records
from .layout import metadata_root
from .model import aliases, compatible_identity, encode, merge_document, normalize

DB_CODES = ('CDFD', 'CMFD', 'CDMD', 'CJFD', 'CPFD')
SCOPE_TYPES = ('CLC', 'UNIT', 'TOPIC', 'ADHOC')


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def root(config):
    return Path(config['raw_root']).expanduser().resolve()


def safe_path(config, relative):
    base = root(config)
    path = (base / relative).resolve()
    if not path.is_relative_to(base) or path == base:
        raise ValueError('invalid_dataset_path')
    return path


def shard_key(value):
    parts = value.split('/')
    if len(parts) != 4:
        raise ValueError('invalid_shard_id')
    db_code, scope_type, scope_key, year = parts
    if (db_code not in DB_CODES or scope_type not in SCOPE_TYPES or
            not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', scope_key) or scope_key in ('.', '..') or
            not re.fullmatch(r'\d{4}', year) or not (year == '0000' or 1978 <= int(year) <= 2100)):
        raise ValueError('invalid_shard_id')
    return dict(shard_id=value, db_code=db_code, scope_type=scope_type, scope_key=scope_key, year=int(year))


def relative_path(shard_id):
    shard_key(shard_id)
    return 'articleInfo/' + shard_id + '.json'


@contextmanager
def writer_lock(config):
    import fcntl
    path = metadata_root(config) / '.writer.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def atomic_bytes(path, data):
    """Verify staged bytes, retain the prior digest, then atomically publish."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    fd, name = tempfile.mkstemp(prefix='.staging-', dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if hashlib.sha256(staged.read_bytes()).hexdigest() != digest:
            raise ValueError('staging_checksum_mismatch')
        if path.exists():
            prior = path.read_bytes()
            if prior == data:
                return digest
            backup_dir = path.parent / '.backups'
            backup_dir.mkdir(exist_ok=True)
            backup = backup_dir / (path.name + '.' + hashlib.sha256(prior).hexdigest())
            if backup.exists():
                if backup.read_bytes() != prior:
                    raise ValueError('backup_checksum_mismatch')
            else:
                with backup.open('xb') as stream:
                    stream.write(prior)
                    stream.flush()
                    os.fsync(stream.fileno())
        os.replace(staged, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return digest
    finally:
        staged.unlink(missing_ok=True)


def atomic_json(path, value):
    return atomic_bytes(path, (encode(value) + '\n').encode('utf-8'))


def read(config, shard_id):
    path = safe_path(config, relative_path(shard_id))
    data = json.loads(path.read_text(encoding='utf-8'))
    if (data.get('schema_version') != 1 or data.get('shard', {}).get('shard_id') != shard_id or
            not isinstance(data.get('records'), list) or not isinstance(data.get('coverage'), dict)):
        raise ValueError('invalid_shard_snapshot')
    return data


def _registry(config, snapshot):
    path = safe_path(config, 'catalogInfo/shards.json')
    catalog = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version': 1, 'shards': {}}
    shard = snapshot['shard']
    catalog['shards'][shard['shard_id']] = {
        **shard, 'path': relative_path(shard['shard_id']), **snapshot['coverage'],
    }
    atomic_json(path, catalog)


def write(config, snapshot):
    shard_id = snapshot['shard']['shard_id']
    digest = atomic_json(safe_path(config, relative_path(shard_id)), snapshot)
    _registry(config, snapshot)
    return digest


def _missing(limit, intervals):
    cursor = 1
    gaps = []
    for start, end in sorted(intervals):
        if start > cursor:
            gaps.append((cursor, min(start - 1, limit)))
        cursor = max(cursor, end + 1)
    if cursor <= limit:
        gaps.append((cursor, limit))
    return [(a, b) for a, b in gaps if a <= b and a <= limit]


def _ranges(intervals):
    return [f'{a}-{b}' for a, b in intervals]


def coverage(snapshot):
    cov = snapshot['coverage']
    total = cov['expected_total']
    intervals = [batch['covered_item_range'] for batch in cov['batches'] if batch.get('covered_item_range')]
    missing = _missing(total, intervals)
    size = cov['page_size']
    missing_pages = set()
    for start, end in missing:
        missing_pages.update(range((start - 1) // size + 1, (end - 1) // size + 2))
    page_gaps = []
    for page in sorted(missing_pages):
        if page_gaps and page == page_gaps[-1][1] + 1:
            page_gaps[-1] = (page_gaps[-1][0], page)
        else:
            page_gaps.append((page, page))
    count = len(snapshot['records'])
    cov.update(collected_unique=count, missing_item_ranges=_ranges(missing),
               missing_page_ranges=_ranges(page_gaps),
               status=('split' if total > 6000 else 'source_no_data' if total == 0 else
                       'complete' if not missing and count > 0 else 'partial'), updated_at=now())
    return cov


def _plan(config, shard_id, expected_total, page_size=50, query_desc='', parent=None):
    shard = shard_key(shard_id)
    if not isinstance(expected_total, int) or expected_total < 0 or not 1 <= page_size <= 50:
        raise ValueError('invalid_shard_plan')
    path = safe_path(config, relative_path(shard_id))
    if path.exists():
        snapshot = read(config, shard_id)
        cov = snapshot['coverage']
        if cov['page_size'] != page_size:
            raise ValueError('page_size_conflict')
        if cov['expected_total'] != expected_total:
            if cov['batches']:
                raise ValueError('expected_total_conflict')
            cov['expected_total'] = expected_total
    else:
        snapshot = {'schema_version': 1, 'shard': {**shard, 'query_desc': query_desc},
                    'coverage': {'expected_total': expected_total, 'page_size': page_size, 'batches': []}, 'records': []}
    if query_desc:
        snapshot['shard']['query_desc'] = query_desc
    if parent:
        shard_key(parent)
        if read(config, parent)['coverage']['status'] != 'split':
            raise ValueError('parent_is_not_split')
        snapshot['shard']['parent_shard_id'] = parent
    coverage(snapshot)
    write(config, snapshot)
    return snapshot


def plan(config, shard_id, expected_total, **kwargs):
    with writer_lock(config):
        return _plan(config, shard_id, expected_total, **kwargs)


class RecordMerger:
    """Index a shard once so batch ingestion scales with records and aliases."""

    def __init__(self, records):
        self.records = records
        self.lookup = {}
        for ordinal, doc in enumerate(records):
            self._index(ordinal, doc)

    def _index(self, ordinal, doc):
        for key in aliases(doc):
            self.lookup.setdefault(key, set()).add(ordinal)

    def add(self, incoming):
        matches = set()
        for kind, value in aliases(incoming):
            for ordinal in self.lookup.get((kind, value), ()):
                if kind == 'dedup_fingerprint' and not compatible_identity(self.records[ordinal], incoming):
                    continue
                matches.add(ordinal)
        if len(matches) > 1:
            raise ValueError('ambiguous_paper_aliases')
        if matches:
            ordinal = matches.pop()
            self.records[ordinal] = merge_document({'document': self.records[ordinal]}, {'document': incoming})
        else:
            ordinal = len(self.records)
            self.records.append(incoming)
        self._index(ordinal, incoming)
        self._index(ordinal, self.records[ordinal])


def merge_records(records, incoming):
    RecordMerger(records).add(incoming)


def stage_batch(config, source, shard_id, items, *, expected_total=None, fmt='auto',
                allow_short_batch=False, short_reason=None):
    if isinstance(items, str):
        if not re.fullmatch(r'\d+-\d+', items):
            raise ValueError('invalid_item_range')
        items = tuple(map(int, items.split('-')))
    start, end = items
    if start < 1 or end < start or end - start + 1 > 500:
        raise ValueError('invalid_item_range')
    if allow_short_batch and not (short_reason or '').strip():
        raise ValueError('short_batch_reason_required')
    with writer_lock(config):
        shard_key(shard_id)
        path = safe_path(config, relative_path(shard_id))
        if not path.exists():
            if expected_total is None:
                raise ValueError('expected_total_required')
            snapshot = _plan(config, shard_id, expected_total)
        else:
            snapshot = read(config, shard_id)
        cov = snapshot['coverage']
        total = cov['expected_total']
        if expected_total is not None and expected_total != total:
            raise ValueError('expected_total_conflict')
        if cov['status'] == 'split':
            raise ValueError('shard_requires_split')
        if end > total:
            raise ValueError('item_range_exceeds_total')
        source = Path(source)
        payload = source.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        shard = snapshot['shard']
        suffix = source.suffix.lower()
        if not re.fullmatch(r'\.[a-z0-9]{1,10}', suffix):
            suffix = '.txt'
        ref = (f'metadata/.evidence/batches/{shard["db_code"]}/'
               f'{shard["scope_type"]}__{shard["scope_key"]}__{shard["year"]:04d}/'
               f'{start:04d}-{end:04d}_{digest[:12]}{suffix}')
        evidence = safe_path(config, ref)
        if evidence.exists() and evidence.read_bytes() != payload:
            raise ValueError('evidence_checksum_mismatch')
        atomic_bytes(evidence, payload)
        parsed = list(iter_records(evidence, fmt, ref_prefix=ref))
        documents = []
        for raw, raw_ref, raw_hash, detected in parsed:
            raw = dict(raw)
            if raw.get('db_code') and raw['db_code'].upper() != shard['db_code']:
                raise ValueError('batch_database_mismatch')
            raw['db_code'] = shard['db_code']
            item = normalize(raw, source=detected, raw_ref=raw_ref, raw_hash=raw_hash)
            if item['db_code'] != shard['db_code'] or (item['document']['degree_year'] or 0) != shard['year']:
                raise ValueError('batch_shard_mismatch')
            documents.append(item['document'])
        count = len(documents)
        declared = end - start + 1
        if count > declared or count == 0 or (count < declared and end != total and not allow_short_batch):
            raise ValueError('batch_count_mismatch')
        merger = RecordMerger(snapshot['records'])
        for doc in documents:
            merger.add(doc)
        batch_id = hashlib.sha256(f'{shard_id}:{start}:{end}:{digest}'.encode()).hexdigest()
        batch = dict(batch_id=batch_id, item_range=[start, end],
                     covered_item_range=[start, start + count - 1],
                     page_range=[(start - 1) // cov['page_size'] + 1, math.ceil(end / cov['page_size'])],
                     format=parsed[0][3], parsed_records=count, evidence_ref=ref,
                     sha256=digest, ingested_at=now())
        if count < declared:
            batch['short_reason'] = short_reason or 'source_final_batch_short'
        if not any(old['batch_id'] == batch_id for old in cov['batches']):
            cov['batches'].append(batch)
        coverage(snapshot)
        write(config, snapshot)
        return snapshot


def status(config, shard_id=None):
    if shard_id:
        snapshot = read(config, shard_id)
        return {'shard': snapshot['shard'], 'coverage': snapshot['coverage']}
    path = safe_path(config, 'catalogInfo/shards.json')
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version': 1, 'shards': {}}


def snapshots(config):
    base = safe_path(config, 'articleInfo')
    for path in sorted(base.glob('*/*/*/*.json')):
        relative = path.relative_to(root(config)).as_posix()
        shard_id = relative[len('articleInfo/'):-5]
        yield relative, read(config, shard_id)
