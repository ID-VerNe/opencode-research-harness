"""Local knowledge layer integrating paper-tools/know with zero-LLM full-text paragraph indexing."""

from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata
import measurements


ROOT = Path(__file__).resolve().parent
PAPERS = ROOT / 'papers'
KNOW_DIR = ROOT.parent / 'paper-tools' / 'know'
DOI_RE = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+', re.I)
HEADING_RE = re.compile(r'^(#{1,6})\s+(.+)$')
FORMATS = {'.pdf', '.md', '.txt'}
INDEX_FORMAT = 2  # Preserve scientific typography, whitespace and PDF layout.


def _load_know_modules():
    """Import paper-tools/know/anchors.py and config.py when available (stdlib-only)."""
    if KNOW_DIR.is_dir() and str(KNOW_DIR) not in sys.path:
        sys.path.insert(0, str(KNOW_DIR))
    try:
        import anchors as know_anchors
        import config as know_config
        return know_anchors, know_config
    except ImportError:
        return None, None


def _normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def anchor_id(paragraph):
    # Compatibility normalization belongs only to the lookup key, never the source text.
    know_anchors, _ = _load_know_modules()
    if know_anchors is not None:
        return know_anchors.anchor_id(paragraph)
    norm = _normalize(paragraph)
    return 'p' + hashlib.sha1(norm.encode('utf-8')).hexdigest()[:8]


def default_db_path():
    env = os.environ.get('KNOW_DB')
    if env:
        return Path(env)
    return ROOT / '.know' / 'index.sqlite'


EXTRA_SCHEMA = '''
CREATE TABLE IF NOT EXISTS papers (
  paper_id        TEXT PRIMARY KEY,
  title           TEXT NOT NULL,
  authors         TEXT NOT NULL,
  year            INTEGER,
  project         TEXT NOT NULL,
  source_rel      TEXT,
  ocr_version     TEXT,
  doi             TEXT,
  identity_status TEXT
);

CREATE TABLE IF NOT EXISTS claims (
  claim_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id),
  concept     TEXT NOT NULL,
  quote       TEXT NOT NULL,
  anchor      TEXT NOT NULL,
  heading_path TEXT NOT NULL,
  model       TEXT NOT NULL,
  prompt_id   TEXT NOT NULL,
  conflicting TEXT,
  rank        INTEGER
);

CREATE VIRTUAL TABLE IF NOT EXISTS claims_fts USING fts5(
  concept, quote, content_rowid='rowid', tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS claims_fts_cjk USING fts5(
  concept, quote, content_rowid='rowid', tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS file_index (
  source_rel  TEXT PRIMARY KEY,
  sha256      TEXT NOT NULL,
  mtime       REAL NOT NULL,
  paper_id    TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  format_version INTEGER NOT NULL DEFAULT 1,
  metadata_sha256 TEXT,
  indexed_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS paragraphs (
  para_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id   TEXT NOT NULL,
  source_rel TEXT NOT NULL,
  page       INTEGER,
  seq        INTEGER NOT NULL,
  anchor     TEXT NOT NULL,
  heading    TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_para_lookup ON paragraphs(paper_id, anchor);
CREATE INDEX IF NOT EXISTS idx_para_source ON paragraphs(source_rel);

CREATE VIRTUAL TABLE IF NOT EXISTS paragraphs_fts USING fts5(
  heading, text, content_rowid='rowid', tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS paragraphs_fts_cjk USING fts5(
  heading, text, content_rowid='rowid', tokenize='trigram'
);
'''


def connect(db_path=None, *, create=True):
    path = Path(db_path) if db_path else default_db_path()
    if not create and not path.is_file():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=15000')
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    if create:
        conn.executescript(EXTRA_SCHEMA)
        if not _versioned(conn):
            conn.execute('ALTER TABLE file_index ADD COLUMN format_version INTEGER NOT NULL DEFAULT 1')
        if not any(r['name'] == 'metadata_sha256' for r in conn.execute('PRAGMA table_info(file_index)')):
            conn.execute('ALTER TABLE file_index ADD COLUMN metadata_sha256 TEXT')
        conn.commit()
    return conn


def _versioned(conn):
    return any(r['name'] == 'format_version' for r in conn.execute('PRAGMA table_info(file_index)'))


def _needs_sync(conn):
    return not _versioned(conn) or bool(conn.execute(
        'SELECT 1 FROM file_index WHERE format_version != ? LIMIT 1', (INDEX_FORMAT,)).fetchone())


def _safe_walk(base_dir):
    """Walk base_dir without following symlinks or Windows junctions."""
    results = []
    stack = [base_dir]
    while stack:
        cur = stack.pop()
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for item in entries:
            if item.name.startswith('.') or item.is_symlink() or item.is_junction():
                continue
            if item.is_dir():
                stack.append(item)
            elif item.is_file():
                results.append(item)
    return results


def _load_doi_maps(papers_dir):
    """Load any paper-prep doi_map.json files inside papers_dir."""
    mapping = {}
    for p in _safe_walk(papers_dir):
        if p.name != 'doi_map.json':
            continue
        try:
            data = json.loads(p.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        items = data.values() if isinstance(data, dict) else data if isinstance(data, list) else []
        for rec in items:
            if not isinstance(rec, dict):
                continue
            stem = rec.get('stem') or rec.get('paper_id') or Path(rec.get('file', '')).stem
            if isinstance(stem, str) and stem:
                key = (p.parent.relative_to(papers_dir), stem)
                # A DOI map belongs to one article directory. Conflicting entries are not an identity.
                mapping[key] = rec if key not in mapping or mapping[key] == rec else {}
    return mapping


def _extract_markdown_paragraphs(text):
    """Split Markdown/TXT into (page=None, heading, paragraph) tuples."""
    out = []
    heading = ''
    for raw in text.splitlines():
        line = raw.rstrip('\r')
        if not line.strip():
            continue
        m = HEADING_RE.match(line.strip())
        if m:
            heading = m.group(2)[:160]
            continue
        out.append((None, heading, line))
    return out


def _extract_pdf_paragraphs(pdf_path):
    """Extract PDF pages into (page_num, heading, paragraph) tuples."""
    from pypdf import PdfReader
    reader = PdfReader(pdf_path)
    out = []
    for page_idx, page in enumerate(reader.pages, 1):
        raw = page.extract_text(extraction_mode='layout') or ''
        blocks = [b.strip('\r\n') for b in re.split(r'\n[ \t]*\n', raw) if b.strip()]
        if len(blocks) == 1 and len(blocks[0]) > 1200:
            lines = raw.splitlines()
            blocks = ['\n'.join(lines[i:i+6]) for i in range(0, len(lines), 6)]
        for block in blocks:
            if block.strip():
                out.append((page_idx, f'p.{page_idx}', block))
    return out


def _file_sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _paper_id_for(rel_posix, companion_pdf_map):
    if rel_posix in companion_pdf_map:
        stem = Path(companion_pdf_map[rel_posix]).stem
    else:
        stem = Path(rel_posix).stem
    slug = re.sub(r'[^A-Za-z0-9\u4e00-\u9fff._-]+', '_', stem).strip('_')
    return slug[:80] or 'paper'


def _delete_source(conn, source_rel):
    rows = conn.execute('SELECT para_id FROM paragraphs WHERE source_rel=?', (source_rel,)).fetchall()
    for r in rows:
        pid = r[0]
        conn.execute('DELETE FROM paragraphs_fts WHERE rowid=?', (pid,))
        conn.execute('DELETE FROM paragraphs_fts_cjk WHERE rowid=?', (pid,))
    conn.execute('DELETE FROM paragraphs WHERE source_rel=?', (source_rel,))
    conn.execute('DELETE FROM file_index WHERE source_rel=?', (source_rel,))


def sync_papers(papers_dir=None, db_path=None):
    """Incrementally index PDF/MD/TXT files in papers_dir into index.sqlite (zero LLM, zero network)."""
    pdir = Path(papers_dir) if papers_dir else PAPERS
    conn = connect(db_path, create=True)
    try:
        all_files = _safe_walk(pdir) if pdir.is_dir() else []
        doi_maps = _load_doi_maps(pdir) if pdir.is_dir() else {}

        pdfs = {p.relative_to(pdir).as_posix(): p for p in all_files if p.suffix.lower() == '.pdf'}
        companion_pdf_map = {}
        pdfs_with_companion = set()
        for p in all_files:
            if p.suffix.lower() == '.md':
                rel = p.relative_to(pdir).as_posix()
                parent_pdf = str(Path(rel).parent.as_posix()) + '.pdf'
                if parent_pdf in pdfs:
                    companion_pdf_map[rel] = parent_pdf
                    pdfs_with_companion.add(parent_pdf)

        targets = []
        for p in all_files:
            if p.suffix.lower() not in FORMATS:
                continue
            rel = p.relative_to(pdir).as_posix()
            # Prefer companion OCR Markdown over raw pypdf when both exist for the same PDF.
            if rel in pdfs_with_companion:
                continue
            kind = 'companion_md' if rel in companion_pdf_map else p.suffix.lower().lstrip('.')
            targets.append((rel, p, kind))

        seen_rels = {rel for rel, _, _ in targets}
        existing_rows = {r['source_rel']: dict(r) for r in conn.execute('SELECT * FROM file_index').fetchall()}
        owners = dict(conn.execute('SELECT paper_id,source_rel FROM papers'))

        removed = 0
        for old_rel in set(existing_rows) - seen_rels:
            with conn:
                _delete_source(conn, old_rel)
            removed += 1

        indexed = 0
        skipped = 0
        errors = []
        for rel, path, kind in targets:
            try:
                stat = path.stat()
                digest = _file_sha256(path)
            except OSError:
                continue
            prev = existing_rows.get(rel)
            source_rel_paper = companion_pdf_map.get(rel, rel)
            doc = Path(source_rel_paper)
            folder = doc.parent
            if folder.name == 'ocr_output' and (folder, doc.stem) not in doi_maps:
                folder = folder.parent
            meta = doi_maps.get((folder, doc.stem), {})
            metadata_sha = hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest()
            paper_id = _paper_id_for(rel, companion_pdf_map)
            if paper_id in owners and owners[paper_id] != source_rel_paper:
                paper_id += '_' + hashlib.sha256(source_rel_paper.encode()).hexdigest()[:12]
            owners[paper_id] = source_rel_paper
            if (prev and prev['sha256'] == digest and prev['format_version'] == INDEX_FORMAT
                    and prev['source_kind'] == kind and prev['paper_id'] == paper_id
                    and prev['metadata_sha256'] == metadata_sha):
                skipped += 1
                continue
            try:
                if kind == 'pdf':
                    paras = _extract_pdf_paragraphs(path)
                else:
                    text = path.read_text(encoding='utf-8-sig')
                    paras = _extract_markdown_paragraphs(text)
            except Exception as exc:
                errors.append(dict(file=rel, error=type(exc).__name__))
                continue

            first_chunk = ' '.join(t for _, _, t in paras[:12])
            doi_match = DOI_RE.search(first_chunk)
            doi = meta.get('doi') or (doi_match.group(0).rstrip('.,;:)') if doi_match else '')
            title = meta.get('canonical_title') or meta.get('title') or (
                next((h for _, h, _ in paras if h and not h.startswith('p.')), paper_id)
            )
            year = meta.get('year')
            id_status = 'clean' if meta.get('verified') else ('extracted' if doi else 'unresolved')

            with conn:
                _delete_source(conn, rel)
                conn.execute(
                    'INSERT INTO papers(paper_id,title,authors,year,project,source_rel,ocr_version,doi,identity_status) '
                    'VALUES (?,?,?,?,?,?,?,?,?) '
                    'ON CONFLICT(paper_id) DO UPDATE SET '
                    'title=excluded.title, year=excluded.year, authors=excluded.authors, source_rel=excluded.source_rel, '
                    'ocr_version=excluded.ocr_version, doi=excluded.doi, identity_status=excluded.identity_status '
                    "WHERE papers.project='researchlab'",
                    (paper_id, title[:200], json.dumps(meta.get('authors', []), ensure_ascii=False),
                     year, 'researchlab', source_rel_paper, kind, doi, id_status),
                )
                for seq, (page, heading, text_val) in enumerate(paras, 1):
                    anc = anchor_id(text_val)
                    cur = conn.execute(
                        'INSERT INTO paragraphs(paper_id,source_rel,page,seq,anchor,heading,text) VALUES (?,?,?,?,?,?,?)',
                        (paper_id, rel, page, seq, anc, heading, text_val),
                    )
                    rid = cur.lastrowid
                    conn.execute('INSERT INTO paragraphs_fts(rowid,heading,text) VALUES (?,?,?)', (rid, heading, text_val))
                    conn.execute('INSERT INTO paragraphs_fts_cjk(rowid,heading,text) VALUES (?,?,?)', (rid, heading, text_val))
                conn.execute(
                    'INSERT OR REPLACE INTO file_index(source_rel,sha256,mtime,paper_id,source_kind,format_version,metadata_sha256) '
                    'VALUES (?,?,?,?,?,?,?)', (rel, digest, stat.st_mtime, paper_id, kind, INDEX_FORMAT, metadata_sha),
                )
            indexed += 1

        total_papers = conn.execute('SELECT COUNT(*) FROM papers').fetchone()[0]
        total_paras = conn.execute('SELECT COUNT(*) FROM paragraphs').fetchone()[0]
        total_claims = conn.execute('SELECT COUNT(*) FROM claims').fetchone()[0]
        return dict(
            synced=True, indexed=indexed, skipped=skipped, removed=removed,
            errors=errors[:10], total_papers=total_papers,
            total_paragraphs=total_paras, total_claims=total_claims,
        )
    finally:
        conn.close()


def validate_kb(db_path=None):
    conn = connect(db_path, create=False)
    if conn is None:
        return dict(ready=False, reason='尚未建立本地知识库索引。请运行 research_know({"action":"sync"}) 或 prep_papers.py 同步 papers/。')
    try:
        papers = conn.execute('SELECT COUNT(*) FROM papers').fetchone()[0]
        claims = conn.execute('SELECT COUNT(*) FROM claims').fetchone()[0]
        paras = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='paragraphs'").fetchone()[0]
        para_count = conn.execute('SELECT COUNT(*) FROM paragraphs').fetchone()[0] if paras else 0
        flagged = conn.execute('SELECT COUNT(*) FROM claims WHERE conflicting IS NOT NULL').fetchone()[0]
        return dict(ready=True, needs_sync=_needs_sync(conn), papers=papers, claims=claims,
                    paragraphs=para_count, flagged_claims=flagged)
    finally:
        conn.close()


def _fts_query(raw):
    tokens = re.findall(r'[A-Za-z0-9\u4e00-\u9fff._-]+', raw.strip())
    if not tokens:
        return ''
    return ' '.join(f'"{t}"' for t in tokens[:8])


def search_kb(query, limit=10, db_path=None):
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise ValueError('query 须为 1–200 字符的非空字符串。')
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError('limit 须为 1–30 的整数。')
    conn = connect(db_path, create=False)
    if conn is None:
        return dict(ready=False, hits=[], reason='尚未建立本地知识库索引，请先调用 research_know({"action":"sync"})。')
    try:
        fts = _fts_query(query)
        like = f'%{query.strip()}%'
        hits = []
        seen_cites = set()

        # 1. Search know claims (if populated via litrev-extract + know ingest)
        claim_rows = []
        if fts:
            for tbl in ('claims_fts', 'claims_fts_cjk'):
                try:
                    claim_rows.extend(conn.execute(
                        f'SELECT c.claim_id, c.paper_id, c.concept, c.quote, c.anchor, c.heading_path, c.conflicting, '
                        f'p.doi, p.source_rel, p.identity_status '
                        f'FROM {tbl} f JOIN claims c ON f.rowid=c.claim_id JOIN papers p ON p.paper_id=c.paper_id '
                        f'WHERE {tbl} MATCH ? ORDER BY rank LIMIT ?',
                        (fts, limit),
                    ).fetchall())
                except sqlite3.OperationalError:
                    pass
        if not claim_rows:
            claim_rows = conn.execute(
                'SELECT c.claim_id, c.paper_id, c.concept, c.quote, c.anchor, c.heading_path, c.conflicting, '
                'p.doi, p.source_rel, p.identity_status '
                'FROM claims c JOIN papers p ON p.paper_id=c.paper_id '
                'WHERE c.concept LIKE ? OR c.quote LIKE ? LIMIT ?',
                (like, like, limit),
            ).fetchall()
        for r in claim_rows:
            cite = f"cite://{r['paper_id']}/{r['anchor']}"
            if cite in seen_cites:
                continue
            seen_cites.add(cite)
            hits.append(dict(
                hit_type='claim', claim_id=r['claim_id'], cite=cite, paper_id=r['paper_id'],
                concept=r['concept'], doi=r['doi'] or '', source_rel=r['source_rel'] or '',
                identity_status=r['identity_status'] or '', heading=r['heading_path'] or '',
                flagged=bool(r['conflicting']), flag_note=r['conflicting'],
                excerpt=r['quote'][:220],
            ))
            if len(hits) >= limit:
                return dict(ready=True, query=query, hits=hits)

        # 2. Search full-text paragraphs (populated by zero-LLM sync_papers)
        has_paras = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paragraphs'").fetchone()
        if has_paras and not _needs_sync(conn):
            para_rows = []
            if fts:
                for tbl in ('paragraphs_fts', 'paragraphs_fts_cjk'):
                    try:
                        para_rows.extend(conn.execute(
                            f'SELECT pr.paper_id, pr.source_rel, pr.page, pr.anchor, pr.heading, pr.text, '
                            f'p.doi, p.identity_status '
                            f'FROM {tbl} f JOIN paragraphs pr ON f.rowid=pr.para_id '
                            f'LEFT JOIN papers p ON p.paper_id=pr.paper_id '
                            f'WHERE {tbl} MATCH ? ORDER BY rank LIMIT ?',
                            (fts, limit),
                        ).fetchall())
                    except sqlite3.OperationalError:
                        pass
            if not para_rows:
                para_rows = conn.execute(
                    'SELECT pr.paper_id, pr.source_rel, pr.page, pr.anchor, pr.heading, pr.text, '
                    'p.doi, p.identity_status '
                    'FROM paragraphs pr LEFT JOIN papers p ON p.paper_id=pr.paper_id '
                    'WHERE pr.text LIKE ? OR pr.heading LIKE ? LIMIT ?',
                    (like, like, limit),
                ).fetchall()
            for r in para_rows:
                cite = f"cite://{r['paper_id']}/{r['anchor']}"
                if cite in seen_cites:
                    continue
                seen_cites.add(cite)
                hits.append(dict(
                    hit_type='paragraph', cite=cite, paper_id=r['paper_id'],
                    doi=r['doi'] or '', source_rel=r['source_rel'] or '',
                    page=r['page'], identity_status=r['identity_status'] or '',
                    heading=r['heading'] or '', excerpt=r['text'][:220],
                ))
                if len(hits) >= limit:
                    break
        return dict(ready=True, query=query, hits=hits, needs_sync=_needs_sync(conn))
    finally:
        conn.close()


def read_anchor(cite=None, paper_id=None, anchor=None, context_window=1, db_path=None):
    if cite:
        m = re.fullmatch(r'cite://([^/\s]+)/(p[0-9a-f]{8})', cite.strip())
        if not m:
            raise ValueError('cite 格式须为 cite://<paper_id>/<p8位十六进制锚点>。')
        paper_id, anchor = m[1], m[2]
    if not paper_id or not anchor:
        raise ValueError('请提供 cite 或同时提供 paper_id 与 anchor。')
    if type(context_window) is not int or not 0 <= context_window <= 3:
        raise ValueError('context_window 须为 0–3 的整数。')
    conn = connect(db_path, create=False)
    if conn is None:
        raise ValueError('尚未建立本地知识库索引。')
    try:
        paper = conn.execute('SELECT * FROM papers WHERE paper_id=?', (paper_id,)).fetchone()
        has_paras = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paragraphs'").fetchone()
        if has_paras:
            if _needs_sync(conn):
                raise ValueError('旧索引可能改写数字，请先离线 sync。')
            rows = conn.execute(
                'SELECT pr.*, f.sha256 FROM paragraphs pr JOIN file_index f USING(source_rel,paper_id) '
                'WHERE pr.paper_id=? AND pr.anchor=? LIMIT 2',
                (paper_id, anchor),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError('锚点对应多个段落，请用 research_paper 按文件和页码回读。')
            if rows:
                row = rows[0]
                lo, hi = max(1, row['seq'] - context_window), row['seq'] + context_window
                neighbors = conn.execute(
                    'SELECT seq, page, anchor, heading, text FROM paragraphs '
                    'WHERE paper_id=? AND source_rel=? AND seq BETWEEN ? AND ? ORDER BY seq',
                    (paper_id, row['source_rel'], lo, hi),
                ).fetchall()
                context = [dict(page=n['page'], cite=f"cite://{paper_id}/{n['anchor']}", excerpt=n['text'][:400])
                           for n in neighbors if n['seq'] != row['seq']]
                page = f" p.{row['page']} layout" if row['page'] else ''
                loc = f"{row['source_rel']}{page} para.{row['seq']} cite://{paper_id}/{anchor}"
                return dict(
                    cite=f'cite://{paper_id}/{anchor}', paper_id=paper_id, anchor=anchor,
                    source_rel=row['source_rel'], page=row['page'], heading=row['heading'],
                    doi=(paper['doi'] if paper else '') or '',
                    identity_status=(paper['identity_status'] if paper else '') or '',
                    locator=loc, content=row['text'][:6000], truncated=len(row['text']) > 6000,
                    context_only=context, source_sha256=row['sha256'],
                )
        raise ValueError('未找到对应原文段落。预提取 claim 仅供定位，请先 sync 或用 research_paper 回读。')
    finally:
        conn.close()


def get_paper_info(paper_id, db_path=None):
    if not isinstance(paper_id, str) or not paper_id.strip():
        raise ValueError('请提供 paper_id。')
    conn = connect(db_path, create=False)
    if conn is None:
        raise ValueError('尚未建立本地知识库索引。')
    try:
        paper = conn.execute('SELECT * FROM papers WHERE paper_id=?', (paper_id,)).fetchone()
        if not paper:
            raise ValueError(f'知识库中没有 paper_id={paper_id}。')
        claims = [dict(r) for r in conn.execute(
            'SELECT claim_id, concept, quote, anchor, heading_path, conflicting FROM claims WHERE paper_id=? LIMIT 20',
            (paper_id,),
        ).fetchall()]
        has_paras = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paragraphs'").fetchone()
        para_count = conn.execute('SELECT COUNT(*) FROM paragraphs WHERE paper_id=?', (paper_id,)).fetchone()[0] if has_paras else 0
        return dict(paper=dict(paper), paragraph_count=para_count, claims=claims)
    finally:
        conn.close()


def flag_claim(claim_id, note, db_path=None):
    if type(claim_id) is not int or claim_id < 1 or not isinstance(note, str) or not note.strip():
        raise ValueError('flag 需要正整数 claim_id 和非空 note。')
    conn = connect(db_path, create=False)
    if conn is None:
        raise ValueError('尚未建立本地知识库索引。')
    try:
        with conn:
            cur = conn.execute('UPDATE claims SET conflicting=? WHERE claim_id=?', (note.strip()[:500], claim_id))
            if not cur.rowcount:
                raise ValueError(f'未找到 claim_id={claim_id}。')
        return dict(flagged=True, claim_id=claim_id, note=note.strip()[:500])
    finally:
        conn.close()


def verify_quote(quote, paper_id=None, limit=5, db_path=None):
    """Cross-check a quote/claim against the indexed local corpus using deterministic anchor matching."""
    if not isinstance(quote, str) or len(quote.strip()) < 4 or len(quote) > 500:
        raise ValueError('quote 须为 4–500 字符的非空字符串。')
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError('limit 须为 1–30 的整数。')
    conn = connect(db_path, create=False)
    if conn is None:
        return dict(ready=False, status='unindexed', matches=[])
    try:
        nq = ' '.join(quote.split())
        has_paras = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paragraphs'").fetchone()
        if not has_paras:
            return dict(ready=True, status='no_paragraphs', matches=[])
        if _needs_sync(conn):
            return dict(ready=False, status='needs_sync', matches=[])
        exact = measurements.quote_pattern(nq)
        # Candidate retrieval via FTS first, or scoped to paper_id
        if paper_id:
            rows = conn.execute(
                'SELECT paper_id, source_rel, page, anchor, heading, text FROM paragraphs WHERE paper_id=?',
                (paper_id,),
            ).fetchall()
        else:
            fts = _fts_query(quote)
            rows = []
            if fts:
                for tbl in ('paragraphs_fts', 'paragraphs_fts_cjk'):
                    try:
                        rows.extend(conn.execute(
                            f'SELECT pr.paper_id, pr.source_rel, pr.page, pr.anchor, pr.heading, pr.text '
                            f'FROM {tbl} f JOIN paragraphs pr ON f.rowid=pr.para_id '
                            f'WHERE {tbl} MATCH ? ORDER BY rank LIMIT 40',
                            (fts,),
                        ).fetchall())
                    except sqlite3.OperationalError:
                        pass
            if not rows:
                rows = conn.execute(
                    'SELECT paper_id, source_rel, page, anchor, heading, text FROM paragraphs WHERE text LIKE ? LIMIT 40',
                    (f'%{quote.strip()[:40]}%',),
                ).fetchall()
        scored = []
        seen = set()
        for r in rows:
            cite = f"cite://{r['paper_id']}/{r['anchor']}"
            identity = (cite, r['source_rel'], r['page'], r['text'])
            if identity in seen:
                continue
            seen.add(identity)
            para = ' '.join(r['text'].split())
            if exact.search(para):
                ratio = 1.0
                status = 'matched'
            else:
                ratio = SequenceMatcher(None, nq.lower(), para.lower()).ratio()
                if len(para) > len(nq):
                    step = max(1, len(nq) // 4)
                    for i in range(0, len(para) - len(nq) + 1, step):
                        sub = SequenceMatcher(None, nq.lower(), para[i:i+len(nq)].lower()).ratio()
                        if sub > ratio:
                            ratio = sub
                        if ratio >= 0.99:
                            break
                status = 'partial' if ratio >= 0.60 else 'unmatched'
            scored.append((ratio, dict(
                status=status, ratio=round(ratio, 3), cite=cite,
                paper_id=r['paper_id'], source_rel=r['source_rel'],
                page=r['page'], heading=r['heading'], excerpt=r['text'][:220],
            )))
        scored.sort(key=lambda x: (x[1]['status'] == 'matched', x[0]), reverse=True)
        top = [item for _, item in scored[:limit]]
        overall = top[0]['status'] if top else 'unmatched'
        return dict(ready=True, status=overall, matches=top)
    finally:
        conn.close()
