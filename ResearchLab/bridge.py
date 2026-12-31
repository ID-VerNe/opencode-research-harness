"""One local request per process. Only the reader and search hook create observations."""

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parent
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))  # uv launches the bridge with -I.
import measurements
import know_layer
import prep_papers

PAPERS = ROOT / 'papers'
HARNESS = ROOT.parent / 'Ichnia' / 'harness'
PAGE = 6000
FORMATS = {'.pdf', '.txt', '.md'}
STATE_CHARS = 10000


def upstream_path():
    if str(HARNESS) not in sys.path:
        sys.path.insert(0, str(HARNESS))


def ichnia():
    upstream_path()
    os.environ['DEEPSEARCH_STATE_DELTA'] = '1'
    from recipe.web_search.agent import research_state
    return research_state


def record(db, kind, locator, url, content):
    cursor = db.execute('INSERT INTO sources(kind,locator,url,content) VALUES (?,?,?,?)',
                        (kind, locator, url, content))
    db.execute('INSERT INTO source_links(id) VALUES (?)', (cursor.lastrowid,))
    return dict(observation_id=f'O{cursor.lastrowid}', kind=kind, locator=locator,
                url=url, content=content)


def paper_path(name):
    # Resolve each component independently; never traverse a link, junction or drive path.
    if not isinstance(name, str) or any(c in name for c in ':\\\x00'):
        raise ValueError('请使用 papers/ 下以 / 分隔的相对路径。')
    path = PAPERS
    for part in name.split('/') if name else []:
        if not part or part.startswith('.') or part.endswith((' ', '.')):
            raise ValueError('目录或文件名无效。')
        path = path / part
        if path.is_reserved() or path.is_symlink() or path.is_junction():
            raise ValueError('不支持链接、目录联接或保留名称。')
    if path.resolve() != path or not path.exists():
        raise ValueError('请核对 papers/ 内的相对路径。')
    return path


def children(folder):
    for item in folder.iterdir():
        try:
            yield paper_path(item.relative_to(PAPERS).as_posix())
        except (OSError, ValueError):
            continue


def paper(db, args):
    name = args.get('file')
    if not name:
        if {'file', 'page', 'layout'} & args.keys():
            raise ValueError('请单独用 file 指定非空相对路径；列目录只用 folder、offset 和 limit。')
        folder = paper_path(args.get('folder', ''))
        start, limit = args.get('offset', 0), args.get('limit', 20)
        if (not folder.is_dir() or type(start) is not int or start < 0
                or type(limit) is not int or not 1 <= limit <= 50):
            raise ValueError('请指定目录、非负 offset 和 1–50 的 limit。')
        items = sorted((p for p in children(folder) if p.is_dir() or
                        (p.is_file() and p.suffix.lower() in FORMATS)),
                       key=lambda p: (p.is_dir(), p.name))
        window = items[start:start+limit]
        return dict(files=[p.relative_to(PAPERS).as_posix() for p in window if p.is_file()],
                    folders=[p.relative_to(PAPERS).as_posix() for p in window if p.is_dir()],
                    next_offset=start+limit if start+limit < len(items) else None)
    path = paper_path(name)
    if 'folder' in args or not path.is_file() or path.suffix.lower() not in FORMATS:
        raise ValueError('请单独用 file 指定 PDF、MD 或 TXT 文件。')
    page = args.get('page', 1)
    offset = args.get('offset', 0)
    if type(page) is not int or page < 1 or type(offset) is not int or offset < 0:
        raise ValueError('页码从 1 开始，字符偏移从 0 开始。')
    extra = {}
    if path.suffix.lower() == '.pdf':
        from pypdf import PdfReader
        pdf = PdfReader(path)
        pages = len(pdf.pages)
        if not 1 <= page <= pages:
            raise ValueError(f'PDF 共 {pages} 页。')
        layout = args.get('layout', False)
        text = pdf.pages[page - 1].extract_text(extraction_mode='layout' if layout else 'plain') or ''
        locator = f'{name} p.{page}'
        if layout:
            locator += ' layout'
            extra.update(layout=True, first_line=text.count('\n', 0, offset)+1,
                         caution='空格仅模拟版面。对照普通提取和原页核查栏、表头、脚注和图注。')
        extra['page'] = page
        companion = path.with_suffix('')
        if companion.is_dir() and not companion.is_symlink() and not companion.is_junction():
            extra['markdown'] = sorted(p.relative_to(PAPERS).as_posix() for p in children(companion)
                                       if p.is_file() and p.suffix.lower() == '.md')[:5]
    else:
        if page != 1 or args.get('layout'):
            raise ValueError('文本文件请用 offset 翻页。')
        pages = 1
        text = path.read_text(encoding='utf-8-sig')
        locator = name
    chunk = text[offset:offset+PAGE]
    if not chunk.strip():
        raise ValueError('没有可用文字，请检查偏移或先对扫描件做 OCR。')
    end = offset + len(chunk)
    full_locator = f'{locator} chars {offset+1}-{end}'
    prev = db.execute("SELECT id FROM sources WHERE kind='paper' AND locator=? AND content=? ORDER BY id LIMIT 1",
                      (full_locator, chunk)).fetchone()
    source = record(db, 'paper', full_locator, '', chunk)
    layout_text = None
    if path.suffix.lower() == '.pdf' and not layout:
        try:
            layout_text = pdf.pages[page - 1].extract_text(extraction_mode='layout') or ''
        except Exception:
            # Preserve the plain receipt for reading, but fail closed on numeric binding.
            layout_text = ''
        db.execute('INSERT INTO source_layout VALUES (?,?)', (source['observation_id'][1:], layout_text))
        extra['layout_available'] = bool(layout_text.strip())
        from pdf_typography import superscripts
        marks = superscripts(pdf.pages[page - 1], text, layout_text, offset, end)
        if marks:
            db.execute('INSERT INTO source_superscripts VALUES (?,?)', (source['observation_id'][1:], json.dumps(marks)))
            extra.update(superscripts=marks, typography_note='同页字形位置支持上标。quote 照录 content 中的 raw；measurement.value 用对应的上标 value，勿改动引文。')
    if path.suffix.lower() == '.md' and (powers := measurements.inline_powers(chunk)):
        extra.update(inline_powers=powers, math_note='此处 value 包括原文的数学定界符和空格，unit 在括号外。照录原文，仍须从同条引文核对指标、条件和单位。')
    hints = measurements.field_hints(source | extra | {'layout_text': layout_text})
    if hints:
        extra.update(field_hints=hints, hint_scope='仅供逐项核对字段。须从本条 content 确认条件与原意；如相符可复制 quote 和 measurement。研究角色 study_role 放在 evidence 层。')
    if prev:
        extra['duplicate_of'] = f'O{prev[0]}'
        extra['duplicate_hint'] = f'本会话已在 O{prev[0]} 读取过相同片段，无需重复读取。'
    return source | extra | dict(pages=pages, next_offset=end if end < len(text) else None,
                                 next_page=page+1 if page < pages and end >= len(text) else None)


def search(db, hits):
    sources = []
    for hit in hits[:12]:
        url = hit.get('url', '')
        text = '\n'.join(str(hit[k]) for k in ('title', 'published', 'content') if hit.get(k))
        if url.startswith(('https://', 'http://')) and text.strip():
            sources.append(record(db, 'websearch', 'search snippet', url, text[:1500]))
    return {'snippets': sources, 'total_hits': len(hits), 'full_text': False}


def observation(db, oid):
    if not isinstance(oid, str) or not re.fullmatch(r'O[1-9][0-9]{0,18}', oid):
        return None
    row = db.execute('SELECT kind,locator,url,content,captured FROM sources WHERE id=?',
                     (oid[1:],)).fetchone()
    if not row:
        return None
    result = dict(row)
    if re.search(r'\.pdf p\.\d+ chars ', row['locator'], re.I):
        saved = db.execute('SELECT marks FROM source_superscripts WHERE id=?', (oid[1:],)).fetchone()
        if saved:
            result['superscripts'] = json.loads(saved[0])
    return result


PAGE_LABEL = re.compile(r'(?i)(?:\bp\.\s*([0-9]+)|第\s*([0-9]+)\s*页)')
REFERENCE = re.compile(r'\[(E[1-9][0-9]*)\]')
NUMBER = re.compile(r'(?<![A-Za-z])[-−+]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?[%％]?')


def review_lines(text, evidence, issues):
    """Use single-source lines only. Treat novel numbers and inference language as prompts for review."""
    flags = []
    conditions = {e['measurement']['condition'] for e in evidence.values() if 'measurement' in e}
    for n, line in enumerate(text.splitlines(), 1):
        ids = set(REFERENCE.findall(line))
        if len(ids) != 1 or not ids <= evidence.keys():
            if len({evidence[i]['measurement']['condition'] for i in ids if i in evidence and 'measurement' in evidence[i]}) > 1:
                flags.append(f'第 {n} 行：涉及不同实验条件，比较或合并前需核对可比性。')
            continue
        eid = ids.pop()
        item = evidence[eid]
        body = re.sub(r'“[^“”]*”|"[^"]*"', '', REFERENCE.sub('', line))
        pages = PAGE_LABEL.findall(body)
        if len(pages) == 1:
            expected = re.search(r'\.pdf p\.(\d+)(?: layout)? (?:chars \d+-\d+|para\.\d+ cite://\S+)$', item['locator'], re.I)
            if not expected or expected[1] != ''.join(pages[0]):
                issues.append(f'第 {n} 行：{eid} 与所标物理页不符或不是 PDF 来源。')
        body = re.sub(r'^\s*\d+[.、)]\s*', '', PAGE_LABEL.sub('', body))
        m = item.get('measurement')
        reference = item['quote']
        if m and m['origin'] == 'calculated_percent':
            reference += ' ' + m['value'] + '%'
        if set(NUMBER.findall(body)) - set(NUMBER.findall(reference)):
            flags.append(f'第 {n} 行：{eid} 引文外的数值需核对计算、单位与分母。')
        if (set(measurements.QUANTITY.findall(body)) - set(measurements.QUANTITY.findall(reference))
                or measurements.labels(body) - measurements.labels(item['quote'])):
            flags.append(f'第 {n} 行：{eid} 数值与单位的组合或统计量标签在引文中未找到。')
        if m:
            if (m['condition'] not in body and any(c in body for c in conditions - {m['condition']})):
                flags.append(f'第 {n} 行：{eid} 出现其他记录的实验条件，请核对组别。')
            sizes = re.findall(r'(?i)\bn\s*=\s*(\d+)', body)
            ratios = re.findall(r'(\d+)\s*/\s*(\d+)', body)
            errors = re.findall(r'±\s*(' + measurements.NUM + ')', body)
            if (any(s != m.get('n') for s in sizes) or any(v != m.get('error') for v in errors)
                    or any(pair != (m.get('numerator'), m.get('denominator')) for pair in ratios)):
                flags.append(f'第 {n} 行：{eid} 样本量、分子/分母或误差与绑定字段不同。')
            if (m['origin'] == 'calculated_percent' and re.search(r'[%％]|百分', body)
                    and not re.search(r'计算|推算|换算|自算', body)):
                flags.append(f'第 {n} 行：{eid} 百分比来自计算，需区别于作者照录。')
    if measurements.STRONG.search(text):
        flags.append('出现较强的因果或外推措辞，请对照样本、对照组与限制。')
    return flags


opposing_ids = measurements.opposing_ids


def quote_position(source, item):
    """Map the submitted quote to the original extraction without counting collapsed whitespace."""
    loc = re.search(r'(?: p\.(\d+)( layout)?)? chars (\d+)-\d+$', source['locator'])
    if not loc or source['kind'] != 'paper':
        return None
    words = list(re.finditer(r'\S+', source['content']))
    norm = ' '.join(w[0] for w in words)
    pos = [j for word in words for j in range(word.start(), word.end()+1)]
    matches = list(quote_pattern(' '.join(item['quote'].split())).finditer(norm))
    if not matches:
        return None
    match = matches[0]
    left, right = pos[match.start()], pos[match.end()-1]
    start = int(loc[3])
    return dict(observation_id=item['observation_id'], page=int(loc[1]) if loc[1] else None,
                layout=bool(loc[2]), first_span=[start+left, start+right], matches=len(matches),
                wide_gap=bool(re.search(r' {4,}|\t', source['content'][left:right+1])))


def comparison_view(db, state, *, matrix_limit=40):
    """Keep legacy measurements in their snapshot, but recheck before using them for comparison."""
    invalid = []
    checked = []
    for item in state['evidence']:
        if 'measurement' in item:
            source = observation(db, item['observation_id'])
            try:
                if (not source or measurements.legacy_anchor(item['locator'])
                        or (source['url'], source['locator']) != (item['url'], item['locator'])
                        or not contains_quote(source['content'], item['quote'])):
                    raise ValueError('缺少完整来源')
                if re.search(r'\.pdf p\.\d+ chars ', item['locator'], re.I):
                    layout = db.execute('SELECT text FROM source_layout WHERE id=?', (item['observation_id'][1:],)).fetchone()
                    source['layout_text'] = layout[0] if layout else None
                measurements.validate(item, source)
            except ValueError:
                invalid.append(item['id'])
                item = {k: v for k, v in item.items() if k != 'measurement'}
        checked.append(item)
    return measurements.compare(state | {'evidence': checked}, matrix_limit=matrix_limit) | {'needs_recheck': invalid}


def comparison_page(db, state, start, *, compact=False):
    """Page by evidence position, retaining unbound and excluded records in their original order."""
    entries = state['evidence']
    if type(start) is not int or not 0 <= start < max(1, len(entries)):
        raise ValueError('comparison_offset 须从 0 开始，不能超出该版本证据范围。')
    view = comparison_view(db, state, matrix_limit=None)
    valid = {row['evidence_id']: row for row in view['matrix']}
    excluded = set(view['needs_recheck'])
    opposing = opposing_ids(state)
    pdfs = {measurements.document(e, set()) for e in entries if not e['url']}
    rows = []
    size = 0
    for e in entries[start:start+10]:
        eid = e['id']
        row = valid.get(eid)
        if row is None:
            row = dict(evidence_id=eid, document=measurements.document(e, pdfs), locator=e['locator'],
                       observation_id=e['observation_id'], opposing=eid in opposing,
                       study_role=e.get('study_role', 'unspecified'),
                       binding='needs_recheck' if eid in excluded else 'unbound')
        else:
            row = row | dict(binding=row['origin'])
        size += len(json.dumps(row, ensure_ascii=False).encode('utf8'))
        if size > 32000:
            if not rows:
                raise ValueError('单条记录过长，请用 version 和 evidence_id 单独回读。')
            break
        rows.append(row)
    end = start + len(rows)
    extra = {}
    if compact:
        # Share only identical descriptive fields on this page. Never infer a
        # missing field, normalize units or detach a value from its provenance.
        shared = {}
        if len(rows) > 1:
            for key in ('metric', 'unit', 'condition', 'subject', 'context', 'setting', 'analyte', 'matrix',
                        'method', 'concentration', 'control', 'limit_definition', 'statistic', 'error_type',
                        'replicate_type', 'not_recorded'):
                if key in rows[0] and all(key in r and r[key] == rows[0][key] for r in rows[1:]):
                    shared[key] = rows[0][key]
        extra['comparison_common'] = shared
        rows = [{k: value for k, value in row.items() if k not in shared} for row in rows]
    return dict(comparison_offset=start, next_comparison_offset=end if end < len(entries) else None, **extra,
                comparison_rows=rows, evidence_total=len(entries), matrix_total=view['matrix_total'],
                needs_recheck_total=len(excluded), reported_field_counts=view['reported_field_counts'],
                bound_by_origin=view['bound_by_origin'], opposing_records=view['opposing_records'],
                opposing_documents=view['opposing_documents'], opposing_primary_documents=view['opposing_primary_documents'],
                scope='按全版证据顺序分页；计数为整版。缺项、未绑定和须重核不构成反例。document 同组只计一份；核对原文须另读编号。')


def error_alternatives(sentence):
    """A list of missing study details in another clause need not qualify the error label."""
    if not re.search(r'或|\bor\b', sentence, re.I):
        return False
    for clause in re.split('[，,]', sentence):
        if not re.search(r'或|\bor\b', clause, re.I):
            continue
        if (not re.match(r'\s*未(?:记录|报告|提供)', clause)
                or re.search(r'误差|标准差|标准误|±|(?<![a-z])(?:SD|SEM?)(?![a-z])|deviation|error', clause, re.I)):
            return True
    return False


def interpretation_signals(text, evidence, excluded):
    """Conservative checks on paraphrases; only explicit single-source label reversals block selection."""
    conflicts, unnamed, strong = set(), set(), []
    # Preserve line numbers and IDs while removing quoted content, even for a multiline quote.
    body = re.sub(r'“[^“”]*”|"[^"]*"', lambda match: '\n' * match[0].count('\n'), text)
    for n, line in enumerate(body.splitlines(), 1):
        ids = set(REFERENCE.findall(line))
        if measurements.STRONG.search(line) and not re.search(r'不能|不应|无法|不足|不代表|未能|没有|\b(?:not|cannot)\b', line, re.I):
            strong.append(n)
        if len(ids) != 1:
            continue
        eid = ids.pop()
        m = evidence.get(eid, {}).get('measurement')
        if eid in excluded or not m or m['origin'] != 'reported':
            continue
        claim = REFERENCE.sub('', line).strip()
        if m['condition'].casefold() not in text.casefold():
            unnamed.add(eid)
        if m.get('error_type') not in ('SD', 'SE') or not m.get('error'):
            continue
        # Do not treat a question, quoted example, negation or hypothetical as an assertion.
        wrong = 'SE' if m['error_type'] == 'SD' else 'SD'
        sd = r'(?:标准差|standard deviation|(?<![a-z])SD(?![a-z]))'
        se = r'(?:标准误(?:差)?|standard error(?: of the mean)?|(?<![a-z])SEM?(?![a-z]))'
        label, expected = (se, sd) if wrong == 'SE' else (sd, se)
        value = r'(?<![\d.])' + re.escape(m['error']) + r'(?![\d.]|[eE][+-]?\d)'
        if m.get('unit'):
            value += r'(?:\s*' + re.escape(m['unit']) + r')?'
        subject = rf'(?:误差(?:项|条)?|±(?:\s*{value})?|{value}|\berror(?: bar)?)'
        relation = r'\s*(?:是|为|表示|代表|指的是|标(?:注)?为|[:：=]|is|represents)\s*'
        for phrase in re.split(r'[。；;！!\n]', claim):
            if error_alternatives(phrase) or re.search(r'若|假[设如]|能否|是否|可能|误[称判读]|错误|不正确|不成立|[？?]|\b(?:if|whether|incorrect|wrong|may|might)\b', phrase, re.I):
                continue
            phrase = re.sub(subject + r'\s*(?:不是|并非|非)\s*' + expected + r'\s*[,，]?\s*而是\s*',
                            '误差是', phrase, flags=re.I)
            for clause in re.split('[，,]', phrase):
                if re.search(r'不|未|无|并非|\b(?:not|cannot|never)\b', clause, re.I):
                    continue
                if (re.search(subject + relation + label, clause, re.I)
                        or re.search(label + relation + value, clause, re.I)):
                    conflicts.add(eid)
    return dict(error_type_conflicts=sorted(conflicts), condition_not_named=sorted(unnamed), strong_claim_lines=strong[:10])


def citation_check(db, state, text):
    """Check explicit references and direct quotes. Never score the inference."""
    evidence = {row['id']: row for row in state['evidence']}
    ids = list(dict.fromkeys(REFERENCE.findall(text)))
    issues = []
    snippets = []
    positions = {}
    if re.search(r'\[E(?=[0-9])(?![1-9][0-9]*\])', text):
        issues.append('编号格式有误，请逐个标为 [E1][E2]。')
    for eid in ids:
        item = evidence.get(eid)
        if not item:
            issues.append(f'{eid}：该版本没有此证据。')
            continue
        source = observation(db, item['observation_id'])
        if (not source or (source['url'], source['locator']) != (item['url'], item['locator'])
                or not contains_quote(source['content'], item['quote'])):
            issues.append(f'{eid}：证据与已保存来源不一致。')
        elif source['kind'] == 'websearch':
            snippets.append(eid)
        elif len(positions) < 20 and (location := quote_position(source, item)):
            positions[eid] = location

    pairs = list(re.finditer(r'(?:“([^“”]*)”|"([^"]*)")(?:[^\S\r\n]*\[(E[1-9][0-9]*)\])?', text))
    if text.count('“') + text.count('”') + text.count('"') != 2 * len(pairs):
        issues.append('有未配对或嵌套的双引号，无法判断引文边界。')
    # Locate the closing delimiter without copying answer text into repair messages.
    unlinked = sum(not match[3] for match in pairs)
    if unlinked:
        places = []
        for index, match in enumerate(pairs, 1):
            if not match[3]:
                line = 1 + text.count('\n', 0, match.end())
                places.append(f'第 {line} 行（全文第 {index} 处）')
                if len(places) == 4:
                    break
        issues.append(f'{unlinked} 处双引号文字缺少紧随其后的 [E编号]。右引号位置：{"、".join(places)}。'
                      '直接引文须与已提交原文相符，编号紧跟同一行右引号。转述、标题和术语去掉双引号，不要猜补编号。')
    matched = 0
    quoted_ids = []
    for index, match in enumerate(pairs, 1):
        curly, straight, eid = match.groups()
        if not eid:
            continue
        if eid in evidence and contains_quote(evidence[eid]['quote'], curly if curly is not None else straight):
            matched += 1
            if eid not in quoted_ids:
                quoted_ids.append(eid)
        else:
            issues.append(f'第 {index} 处引文：未在 {eid} 的已提交引文中连续匹配。')
    review = review_lines(text, evidence, issues)
    for eid in ids:
        if eid in evidence and measurements.legacy_anchor(evidence[eid]['locator']):
            review.append(f'{eid}：旧版锚点可能包含邻段或归一化数字，须重新回读原文。')
    for eid, location in positions.items():
        if location['matches'] > 1 or location['wide_gap']:
            review.append(f'{eid}：原文重复或跨过版面空白，请核对物理页、表头和栏位。')
    if snippets and not re.search(r'检索片段|检索摘要|搜索片段|搜索摘要|snippet', text, re.I):
        review.append('有检索片段未明确标注，不能作为全文证据。')
    missing = sorted(opposing_ids(state).difference(ids))
    if missing:
        review.insert(0, '未引用反证 ' + ','.join(missing[:8]) + '，需判断是否影响结论。')
    comparison = comparison_view(db, state)
    signals = interpretation_signals(text, evidence, comparison['needs_recheck'])
    if signals['error_type_conflicts']:
        review.insert(0, '转述的 SD/SE 与已绑定误差类型冲突：' + ','.join(signals['error_type_conflicts'][:8]))
    if comparison['needs_recheck']:
        review.insert(0, '历史绑定未通过当前规则，已排除出比较矩阵，须回读后核对：' + ','.join(comparison['needs_recheck'][:8]))
    if comparison['opposing_records'] > comparison['opposing_documents']:
        review.insert(0, f"已标反证 {comparison['opposing_records']} 条，按文档及配套文件归为 {comparison['opposing_documents']} 组。保留每条编号，不能推断独立反例数。")
    if gaps := comparison['reported_gaps']:
        details = '；'.join(f'{key}: {",".join(rows[:5])}' for key, rows in gaps.items())
        review.insert(0, '以下报告值未分项记录可比条件，按各自引文核对。缺项本身不构成反例：' + details)
    if pending := comparison['pending_comparisons']:
        review.insert(0, '须核对单位、浓度换算或检测限判据，不能仅据写法差异判定实验条件相异：' + ','.join(pending[:8]))
    if comparison['companion_disagreements']:
        review.insert(0, 'PDF 与配套 Markdown 的测量字段不一致，请回查原 PDF 并保留差异。')
    elif comparison['possible_disagreements']:
        review.insert(0, '同指标、同条件的结构化记录存在差异；保留双方数据并回查原页。')
    if comparison['non_comparable_matrices']:
        review.append('同分析物在不同样品基质下有记录，直接排名或合并前需分层比较。')
    elif comparison.get('non_comparable_strata'):
        review.append('同对象与指标在不同实验条件/数据集/队列下有记录，直接排名或合并前需分层比较。')
    if comparison['unit_mismatches']:
        review.append('同分析物与指标存在不同单位（如摩尔浓度与质量浓度），换算前不可直接比较数值大小。')
    if comparison['comparison_gaps']:
        fields = sorted({field for gap in comparison['comparison_gaps'] for field in gap['fields']})
        review.append('同条件记录存在不同或缺失的比较字段，须分层核对：' + '、'.join(fields))
    cited_reviews = [eid for eid in comparison['review_citations'] if eid in ids]
    if cited_reviews and not re.search(r'综述|转引|二次引用|review', text, re.I):
        review.insert(0, '引用了综述转引证据 ' + ','.join(cited_reviews[:6]) + '，不能当作独立原始实验重复计数。')
    cited_dups = [eid for eid in comparison['duplicate_reports'] if eid in ids]
    if cited_dups and not re.search(r'重复|同源|同一研究|副本|duplicate', text, re.I):
        review.insert(0, '引用了疑似重复报告证据 ' + ','.join(cited_dups[:6]) + '，请说明同源关系避免重复计数。')
    if any(len(set(group).intersection(ids)) > 1 for group in comparison['shared_doi_groups']):
        review.insert(0, '多条引文或链接出现同一 DOI，需追查原始研究，避免重复计数。')
    if any(len(set(group).intersection(ids)) > 1 for group in comparison['matching_reports']):
        review.append('不同文件报告的测量字段相同。请核对转引和原始样本，数值相同不能确定研究同源或独立。')
    unbound = []
    unbound_no_reason = []
    inferred_ids = []
    for eid in ids:
        if eid not in evidence:
            continue
        e = evidence[eid]
        if ('measurement' not in e or eid in comparison['needs_recheck']) and NUMBER.search(e['quote']):
            unbound.append(eid)
            if not e.get('unbound_reason'):
                unbound_no_reason.append(eid)
        if 'measurement' in e:
            if e['measurement'].get('origin') == 'inferred':
                inferred_ids.append(eid)
                review.append(f'{eid}：属于模型推断值（origin=inferred），未经原文数值直接绑定，需人工核对。')
            notes = review_lines(e['claim'] + f' [{eid}]', evidence, [])
            if notes:
                review.append(f'{eid}：核对证据主张与绑定字段。' + notes[0].split('：', 1)[-1])
        if '±' in e['quote'] and not measurements.labels(e['quote']) & {'SD', 'SE'}:
            review.append(f'{eid}：± 的定义未确认。')
        if measurements.STRONG.search(e['claim']):
            review.append(f'{eid}：主张含强因果或外推措辞，需核对研究设计。')
    if unbound_no_reason:
        pass  # Reported explicitly via unbound_without_reason to keep review_flags focused.
    if '证伪' in text:
        if not opposing_ids(state):
            review.insert(0, '当前无已记录的反证，不能声称证伪。')
        elif any(r['status'] == 'unresolved' for r in state['requirements']):
            review.insert(0, '仍有未决条件，证据不足不能当作证伪。')
    if state['blockers'] and not re.search(r'限制|局限|未|不确定|不足|待查|不能|无法', text):
        review.append('已记录阻碍，回答未明确说明限制。')
    draft_ids = set(REFERENCE.findall(state['draft_answer']))
    if draft_ids and draft_ids != set(ids):
        review.append('与本版草稿引用的证据集合不同，请核对变更和遗漏。')
    status = 'issues' if issues else 'matched' if ids else 'no_citations'
    return dict(status=status, citation_ids=ids, matched_quotes=matched, quoted_ids=quoted_ids,
                unlinked_quotes=unlinked, snippet_ids=snippets,
                 issues=issues, review_flags=review[:10], missing_opposing=missing, interpretation=signals,
                numeric_unbound=unbound, unbound_without_reason=unbound_no_reason,
                inferred_measurements=inferred_ids, comparison=comparison, verification_passed=False, positions=positions,
                scope='核对编号、双引号直接引文及单证据行的单一 p.N/第N页标注。review_flags 为人工复核提示，不判断推论。')


quote_pattern = measurements.quote_pattern


def contains_quote(content, quote):
    excerpt = ' '.join(quote.split())
    return bool(excerpt and quote_pattern(excerpt).search(' '.join(content.split())))


def progress(state):
    """A bounded index, never a replacement for the complete version or its sources."""
    if not state:
        return None
    def brief(value):
        return value if len(value) <= 130 else value[:129] + '…'
    opposing = opposing_ids(state)
    evidence = sorted(reversed(state['evidence']), key=lambda row: row['id'] not in opposing)
    return dict(answer_status=state['answer_status'],
                counts={k: len(v) for k, v in state.items() if isinstance(v, list)},
                requirements=[(brief(r['id']), r['status'], brief(r['condition']))
                              for r in sorted(state['requirements'], key=lambda r: r['status'] == 'supported')[:4]],
                candidates=[(brief(c['id']), c['status'], brief(c['answer']))
                            for c in state['candidates'][:3]],
                evidence=[dict(id=brief(e['id']), observation_id=e['observation_id'],
                               claim=brief(e['claim']), opposing=e['id'] in opposing)
                          for e in evidence[:5]],
                **{k: [brief(x) for x in state[k][-3:]] for k in ('next_checks', 'blockers', 'conflicts')})


def version_changes(before, after, start):
    """Adjacent snapshots only. Keep the page small even for a long quote or draft."""
    if type(start) is not int or start < 0:
        raise ValueError('change_offset 须为非负整数。')
    changes = []
    old_links, new_links = measurements.opposing_links(before), measurements.opposing_links(after)
    prior, current = ({eid for eid, _, _ in links} for links in (old_links, new_links))
    for eid in sorted(prior ^ current):
        changes.append(dict(field='opposing', id=eid, before=eid in prior, after=eid in current))
    # A global transition already has a row above. Surface partial changes separately.
    for link in sorted(old_links ^ new_links):
        eid, owner, owner_id = link
        if eid in prior and eid in current:
            changes.append(dict(field='opposing_link', id=eid, owner=owner, owner_id=owner_id,
                                before=link in old_links, after=link in new_links))
    for field in ('requirements', 'candidates', 'evidence'):
        old, new = ({r['id']: r for r in state[field]} for state in (before, after))
        for key in dict.fromkeys([*old, *new]):
            if old.get(key) == new.get(key):
                continue
            action = 'add' if key not in old else 'delete' if key not in new else 'update'
            change = dict(field=field, id=key, action=action)
            for side, table in [('before', old), ('after', new)]:
                if key in table:
                    row = table[key]
                    change[side] = {k: row[k] for k in ('observation_id', 'study_role') if k in row} if field == 'evidence' else row
            changes.append(change)
    def keyed(rows):
        return {json.dumps(r, ensure_ascii=False, sort_keys=True): r for r in rows}

    for field in ('conflicts', 'investigated', 'blockers', 'next_checks'):
        old, new = keyed(before[field]), keyed(after[field])
        changes.extend(dict(field=field, before=v) for k, v in old.items() if k not in new)
        changes.extend(dict(field=field, after=v) for k, v in new.items() if k not in old)
    for field in ('answer_status', 'draft_answer'):
        if before[field] != after[field]:
            changes.append(dict(field=field, before=before[field], after=after[field]))
    if start > len(changes):
        raise ValueError('change_offset 超出变更范围。')
    page = []
    size = 0
    for index, row in enumerate(changes[start:start+15], start):
        length = len(json.dumps(row, ensure_ascii=False).encode('utf8'))
        if length > 12000:
            row = dict(field=row['field'], omitted=True, change_index=index,
                       **{k: row[k] for k in ('action', 'id') if k in row and len(row[k]) < 100})
            length = len(json.dumps(row, ensure_ascii=False).encode('utf8'))
        if size + length > 24000:
            break
        page.append(row)
        size += length
    end = start + len(page)
    return dict(changes=page, change_offset=start, change_total=len(changes),
                next_change_offset=end if end < len(changes) else None,
                scope='仅列相邻版本净变化，忽略排序。证据只列索引；原文及 omitted 项须回读对应版本。此页不能确认单版或授权提交。')


def state_view(state, args):
    if 'evidence_id' in args:
        item = next((e for e in state['evidence'] if e['id'] == args['evidence_id']), None)
        if not item:
            raise ValueError('该版本没有此证据。')
        return dict(evidence=item)
    if 'query' in args or args.get('opposing_only'):
        q_str = args.get('query', '')
        if not isinstance(q_str, str) or len(q_str) > 200:
            raise ValueError('query 须为不超过 200 字符的字符串。')
        opposing_only = bool(args.get('opposing_only', False))
        opposing = opposing_ids(state)
        needle = q_str.strip().lower()
        start = args.get('match_offset', 0)
        if type(start) is not int or start < 0:
            raise ValueError('match_offset 须为非负整数。')
        matches = []
        for e in state['evidence']:
            if opposing_only and e['id'] not in opposing:
                continue
            if needle:
                haystack = json.dumps(e, ensure_ascii=False).lower()
                if needle not in haystack:
                    continue
            matches.append(e | {'opposing': e['id'] in opposing})
        return dict(matches=matches[start:start+15], total_matches=len(matches), truncated=len(matches) > start+15,
                    next_match_offset=start+15 if len(matches) > start+15 else None)
    raw = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
    width = args.get('part_size', STATE_CHARS)
    if type(width) is not int or not 1 <= width <= 16000:
        raise ValueError('part_size 超出范围。')
    if len(raw) <= width and 'part' not in args:
        return dict(state=state)
    count = (len(raw) + width - 1) // width
    if 'part' not in args:
        return dict(state=progress(state), partial=True, parts=count, state_chars=len(raw),
                    state_sha256=hashlib.sha256(raw.encode('utf8')).hexdigest(),
                    next='这里只是索引，不能提交。逐次单独用相同 version 和 part=1 至 parts 读完整快照；改变 part_size 时从 1 重新读。')
    part = args['part']
    if type(part) is not int or not 1 <= part <= count:
        raise ValueError(f'快照分段范围：1–{count}。')
    return dict(part=part, parts=count, part_size=width, state_json=raw[(part-1)*width:part*width])


def recovery(db, version):
    mark = db.execute('SELECT source_id FROM checkpoints WHERE version=?', (version,)).fetchone()
    total = db.execute('SELECT COALESCE(MAX(id),0) FROM sources').fetchone()[0]
    first = db.execute('SELECT MIN(id) FROM source_links').fetchone()[0]
    unlinked = db.execute('SELECT COUNT(*) FROM source_links WHERE linked IS NULL').fetchone()[0]
    ids = db.execute('SELECT id FROM source_links WHERE linked IS NULL ORDER BY id DESC LIMIT 8')
    question = db.execute('SELECT question FROM research_topic WHERE id=1').fetchone()
    first_prompt = db.execute('SELECT id, length(text), substr(text,1,1500) FROM user_prompts ORDER BY id LIMIT 1').fetchone()
    latest = db.execute('SELECT id, length(text), text FROM user_prompts ORDER BY id DESC LIMIT 1').fetchone()
    revisions = [dict(version=r[0], text=r[1], **({'prompt_id': r[2]} if r[2] is not None else {})) for r in db.execute(
        'SELECT r.version, r.text, p.prompt_id FROM topic_revisions r '
        'LEFT JOIN revision_prompts p ON p.revision_id=r.id ORDER BY r.id DESC LIMIT 5').fetchall()][::-1]
    return dict(sources=total, since_commit=total-mark[0] if mark else None if version else total,
                original_question=question[0] if question else first_prompt[2] if first_prompt and not version else None,
                first_prompt_id=first_prompt[0] if first_prompt else None,
                first_prompt_chars=first_prompt[1] if first_prompt else None,
                latest_prompt_id=latest[0] if latest else None, latest_prompt_chars=latest[1] if latest else None,
                latest_no_commit=bool(latest and re.search('不提交|不要提交|无需提交|禁止提交', latest[2])),
                user_revisions=revisions,
                tracked_from=first, unlinked_count=unlinked, unlinked_preview=[f'O{r[0]}' for r in ids])


def read_subset(db, args):
    if 'prompt_id' in args:
        pid, start, width = args['prompt_id'], args.get('offset', 0), args.get('length', 1500)
        if (set(args) - {'prompt_id', 'offset', 'length'} or type(pid) is not int or not 1 <= pid < 2**63
                or type(start) is not int or not 0 <= start < 2**63 - 1 or type(width) is not int or not 1 <= width <= PAGE):
            raise ValueError('prompt_id 单独使用，可配 offset 和 length（1–6000）。')
        row = db.execute('SELECT substr(text,?,?), length(text) FROM user_prompts WHERE id=?',
                         (start + 1, width, pid)).fetchone()
        if not row or start >= row[1]:
            raise ValueError('本会话没有该用户问题或偏移超出范围。')
        return dict(prompt_id=pid, text=row[0], total_chars=row[1], offset=start,
                    next_offset=start+width if start+width < row[1] else None)
    if 'unlinked_after' in args:
        start = args['unlinked_after']
        if set(args) != {'unlinked_after'} or type(start) is not int or not 0 <= start < 2**63:
            raise ValueError('unlinked_after 单独使用，从 0 开始。')
        rows = db.execute('SELECT s.id,kind,locator,url FROM source_links l JOIN sources s ON s.id=l.id '
                          'WHERE linked IS NULL AND l.id>? ORDER BY l.id LIMIT 11', (start,)).fetchall()
        return dict(unlinked=[dict(observation_id=f'O{r[0]}', kind=r[1], locator=r[2][:200], url=r[3][:200])
                              for r in rows[:10]], next_after=rows[9][0] if len(rows) > 10 else None)
    if set(args) - {'observation_id', 'offset', 'length'} or 'observation_id' not in args:
        raise ValueError('请单独指定来源编号和可选的分段参数。')
    oid = args['observation_id']
    row = observation(db, oid)
    if not row:
        raise ValueError('当前会话没有这条来源。')
    if 'offset' in args or 'length' in args:
        start, width = args.get('offset', 0), args.get('length', 1500)
        text = row['content']
        if type(start) is not int or type(width) is not int or not 0 <= start < len(text) or not 1 <= width <= PAGE:
            raise ValueError('来源内 offset 从 0 开始，length 为 1–6000。')
        end = start + width
        if 'superscripts' in row:
            row['superscripts'] = [m for m in row['superscripts'] if start <= m['offset'] and m['offset'] + len(m['raw']) <= end]
        row.update(content=text[start:end], offset=start, next_offset=end if end < len(text) else None,
                   total_chars=len(text))
    return {'observation_id': oid, **row}


def review_packet(db, state, args):
    """Compare only the recorded answer and a distinct, citation-checked draft of the same version."""
    answer = args['text']
    check = citation_check(db, state, answer)
    if check['status'] != 'matched':
        raise ValueError('先更正原回答的编号或引文，再进行独立复查。')
    if check['missing_opposing'] and not args.get('deep'):
        raise ValueError('原回答漏引已标反证，请先补充反证或使用深度复查。')
    candidates = {'C0': answer}
    draft = state['draft_answer']
    if not args.get('deep') and draft.strip() and draft.strip() != answer.strip():
        draft_check = citation_check(db, state, draft)
        if draft_check['status'] == 'matched' and not draft_check['missing_opposing']:
            candidates['C1'] = draft
    packet = dict(question=args['question'], candidates=candidates,
                  evidence=state['evidence'], requirements=state['requirements'],
                  conflicts=state['conflicts'], blockers=state['blockers'], next_checks=state['next_checks'],
                  review_flags=check['review_flags'], comparison=check['comparison'], interpretation=check['interpretation'],
                  missing_opposing=check['missing_opposing'], numeric_unbound=check['numeric_unbound'],
                  matched_quotes=check['matched_quotes'], citation_ids=check['citation_ids'],
                  inferred_measurements=check['inferred_measurements'], unbound_without_reason=check['unbound_without_reason'])
    if len(json.dumps(packet, ensure_ascii=False)) > 16000:
        raise ValueError('复查材料超过 16000 字符，未截断证据或请求模型。请分题复核。')
    # Explicit resume must never open a new request, even when the old ID has no journal.
    created = False
    if not args.get('resume_only'):
        created = db.execute('INSERT OR IGNORE INTO review_requests VALUES (?,?)',
                             (args['request_id'], args['version'])).rowcount == 1
    if created and args.get('deep'):
        # Persist the initial answer in the request transaction. A process may
        # exit after accepting the command but before reserving its first call.
        initial = dict(calls=0, candidates=candidates, done=False, rounds=[],
                       question_sha256=hashlib.sha256(args['question'].encode('utf8')).hexdigest())
        db.execute('INSERT INTO review_journal(request_id,version,state) VALUES (?,?,?)',
                   (args['request_id'], args['version'], json.dumps(initial, ensure_ascii=False)))
    if not created:
        saved = db.execute('SELECT state FROM review_journal WHERE request_id=? AND version=?',
                           (args['request_id'], args['version'])).fetchone()
        if saved:
            journal = json.loads(saved['state'])
            if (not journal.get('done') and args.get('deep') and type(journal.get('calls')) is int
                    and journal.get('question_sha256') == hashlib.sha256(args['question'].encode('utf8')).hexdigest()
                    and journal.get('candidates', {}).get('C0') == answer):
                packet['journal'] = journal
                return packet
        raise ValueError('复查预算已用完，或断点缺少匹配的原问题、版本或回答，不重复请求。')
    return packet


def validate_review_progress(prior, state, reserve):
    """Keep recorded verdicts across retries. Only the pending revision may be completed."""
    pool = state['candidates']
    before, rounds = prior.get('rounds', []), state.get('rounds', [])
    attempts = state.get('attempts', 0)
    if (not isinstance(rounds, list) or not len(before) <= len(rounds) <= min(3, len(before) + 1)
            or type(attempts) is not int or not prior.get('attempts', 0) <= attempts <= 2):
        raise ValueError('审查轮次或选择次数异常。')
    for old, new in zip(before, rounds):
        if old == new:
            continue
        if (not old.get('awaiting_revision') or not isinstance(new, dict) or 'revision' not in new
                or {k: v for k, v in old.items() if k != 'awaiting_revision'} !=
                   {k: v for k, v in new.items() if k not in ('revision', 'reject_reason')}):
            raise ValueError('不能改写已保存的审查结论。')
    for key in ('finalist', 'selection_check'):
        if prior.get(key) is not None and prior[key] != state.get(key):
            raise ValueError('不能改写选优或选后审查记录。')
    reviews = rounds.copy()
    if 'selection_check' in state:
        reviews.append(state['selection_check'])
    if any(not isinstance(r, dict) or r.get('checked') not in pool or r.get('verdict') not in
           ('supported', 'uncertain', 'unsupported', 'unparseable') for r in reviews):
        raise ValueError('审查记录缺少候选或结论。')
    spent = len(reviews) + sum('revision' in r for r in rounds) + attempts
    if spent > prior['calls'] + int(reserve):
        raise ValueError('审查记录超出已预留的请求数。')
    if not state.get('done'):
        if 'decision' in state:
            raise ValueError('审查尚未结束。')
        return
    decision = state.get('decision')
    audits = state.get('candidate_audits')
    if (reserve or not rounds or any(r.get('awaiting_revision') for r in rounds)
            or not isinstance(audits, dict) or audits.keys() != pool.keys()
            or not isinstance(decision, dict) or set(decision) != {'selected_id', 'fallback'}
            or type(decision['fallback']) is not bool):
        raise ValueError('审查结果或候选核对记录不完整。')
    selected = decision['selected_id']
    if selected is None and decision['fallback']:
        return
    verdicts = {r['verdict'] for r in reviews if r['checked'] == selected}
    audit = audits.get(selected) or {}
    if (not verdicts.intersection(('supported', 'uncertain')) or 'unsupported' in verdicts
            or audit.get('missing_opposing') != [] or audit.get('missing_required_quotes') != []
            or audit.get('interpretation', {}).get('error_type_conflicts') != []
            or 'finalist' in state and state['finalist']['id'] != selected):
        raise ValueError('最终候选未通过审查或缺少有效自检。')
    state['decision'] = decision | dict(answer_sha256=hashlib.sha256(pool[selected].encode('utf8')).hexdigest())


def select_review(raw, candidates, selection_only=False):
    upstream_path()
    from recipe.web_search.agent.candidate_selection import parse_choice
    try:
        value = json.loads(raw.strip().removeprefix('```json').removesuffix('```').strip())
        fields = {'candidate_id', 'rationale'} if selection_only else {'verdict', 'candidate_id', 'rationale'}
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError('unexpected format')
        verdict = value.pop('verdict', 'uncertain')
        if verdict not in ('supported', 'uncertain', 'unsupported'):
            raise ValueError('invalid verdict')
        identity, rationale = parse_choice(json.dumps(value), candidates)
        if not rationale.strip():
            raise ValueError('missing rationale')
    except (TypeError, ValueError):
        return dict(verdict='unparseable', selected_id=None, verification_passed=False)
    return dict(verdict=verdict, selected_id=identity, rationale=rationale[:500],
                selected_text=candidates[identity], verification_passed=False)


def follow_up_ids(state):
    return {eid for check in state['next_checks'] if re.search(r'\w', REFERENCE.sub('', check))
            for eid in REFERENCE.findall(check)}


def check_comparison_updates(state, merged, explained):
    """Require a new outcome per added document when revisiting a multi-document question."""
    previous = {r['id']: r for r in state['requirements']}
    updates = [r for r in merged['requirements'] if r['id'] in previous and
               len(previous[r['id']]['evidence']) >= 2 and r['evidence'] != previous[r['id']]['evidence']]
    if not updates:
        return
    # Use the same PDF set on both sides so a newly imported companion cannot
    # turn a spelling change in the document key into a new study.
    pdfs = {measurements.document(e, set()) for s in (state, merged) for e in s['evidence'] if not e['url']}
    def documents(snapshot):
        return {e['id']: measurements.document(e, pdfs) for e in snapshot['evidence'] if not e['url']
                and e.get('study_role') not in ('review_citation', 'duplicate_report')}
    old, new = documents(state), documents(merged)
    for req in updates:
        prior = {old[eid] for eid in previous[req['id']]['evidence'] if eid in old}
        if len(prior) < 2:
            continue
        added = {}
        for eid in req['evidence']:
            if eid in new and new[eid] not in prior:
                added.setdefault(new[eid], set()).add(eid)
        for ids in added.values():
            if not ids.intersection(explained):
                choices = ' 或 '.join(f'[{eid}]' for eid in sorted(ids))
                raise ValueError(f"{req['id']} 新增比较文档，须在 investigated.add 的 outcome 中写明 {choices} 和维持或修改判断的理由。")


def validate_delta(research, runtime, args):
    """Pass the original delta schema to Ichnia; keep extensions in the same snapshot."""
    if (set(args) != {'base_version', 'patch'} or type(args['base_version']) is not int
            or args['base_version'] != runtime._research_version):
        return research.validate(args, runtime)  # upstream error messages for invalid requests
    data = research.state_delta.merge(runtime._research_state, args['patch'])
    bound = {}
    unbound_reasons = {}
    study_roles = {}
    valid_roles = {'primary_study', 'review_citation', 'duplicate_report', 'unspecified'}
    previous = {e['id']: e for e in (runtime._research_state or {}).get('evidence', [])}
    for row in data['evidence']:
        if 'study_role' in row:
            role = row.pop('study_role')
            if role not in valid_roles:
                raise ValueError(row['id'] + ': study_role 须为 primary_study、review_citation、duplicate_report 或 unspecified。')
            study_roles[row['id']] = role
        if 'unbound_reason' in row:
            reason = row.pop('unbound_reason')
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
                raise ValueError(row['id'] + ': unbound_reason 须为 1–200 字符的非空字符串。')
            unbound_reasons[row['id']] = reason.strip()
        if 'measurement' in row:
            if row['id'] in unbound_reasons:
                raise ValueError(row['id'] + ': 不能同时填写 measurement 和 unbound_reason。')
            bound[row['id']] = row.pop('measurement')
        elif 'measurement' in previous.get(row['id'], {}):
            raise ValueError(row['id'] + ': 更新时请保留 measurement；需撤回时显式删除旧记录。')
    merged = research.validate_full(dict(base_version=args['base_version'], state=data), runtime)
    follow_up = follow_up_ids(merged)
    prior_tasks = follow_up_ids(runtime._research_state) if runtime._research_state else set()
    for row in merged['evidence']:
        if row['id'] in study_roles:
            row['study_role'] = study_roles[row['id']]
        if row['id'] in unbound_reasons:
            row['unbound_reason'] = unbound_reasons[row['id']]
        if row['id'] in bound:
            row['measurement'] = bound[row['id']]
        if (previous.get(row['id'], {}).get('unbound_reason') and NUMBER.search(row['quote'])
                and row['id'] not in bound and row['id'] not in unbound_reasons):
            raise ValueError(f"{row['id']}: 数字仍未绑定，请保留 unbound_reason 和核对任务。")
        # Grandfather unchanged old snapshots. Do not silently drop a linked task
        # while its data still carries an unresolved binding reason.
        if (row['id'] in unbound_reasons and row['id'] not in follow_up
                and (row != previous.get(row['id']) or row['id'] in prior_tasks)):
            raise ValueError(f"{row['id']}: unbound_reason 须在 next_checks 中保留带 [{row['id']}] 的具体核对任务。")
        if row == previous.get(row['id']):
            continue  # Keep an unchanged historical receipt readable under a stricter contract.
        if measurements.legacy_anchor(row['locator']):
            raise ValueError('旧版锚点缺少段落边界，请重新 sync 并回读原文。')
        if row['id'] in bound:
            try:
                measurements.validate(row, runtime._research_observations[row['observation_id']])
            except ValueError as exc:
                raise ValueError(row['id'] + ': ' + str(exc)) from exc
    return merged


def know_op(db, args):
    action = args.get('action')
    if action == 'validate':
        return know_layer.validate_kb()
    if action == 'sync':
        return know_layer.sync_papers(papers_dir=PAPERS, db_path=know_layer.default_db_path())
    if action == 'search':
        return know_layer.search_kb(args.get('query', ''), limit=args.get('limit', 10))
    if action == 'paper':
        return know_layer.get_paper_info(args.get('paper_id', ''))
    if action == 'flag':
        return know_layer.flag_claim(args.get('claim_id'), args.get('note', ''))
    if action == 'verify_quote':
        return know_layer.verify_quote(args.get('quote', ''), paper_id=args.get('paper_id'), limit=args.get('limit', 5))
    if action == 'read_anchor':
        res = know_layer.read_anchor(
            cite=args.get('cite'), paper_id=args.get('paper_id'),
            anchor=args.get('anchor'), context_window=args.get('context_window', 1),
        )
        path = paper_path(res['source_rel'])
        if not path.is_file() or know_layer._file_sha256(path) != res.pop('source_sha256'):
            raise ValueError('索引与当前文件不一致，请先 sync 再回读。')
        # Record the retrieved paragraph as a session observation so commit_research_state & audit can cite it directly.
        source = record(db, 'paper', res['locator'], '', res['content'])
        return source | {k: v for k, v in res.items() if k not in ('locator', 'content')}
    raise ValueError('know.action 须为 validate、sync、search、read_anchor、paper、flag 或 verify_quote。')


def prep_op(args):
    action = args.get('action')
    folder = paper_path(args.get('folder', ''))
    if not folder.is_dir():
        raise ValueError('folder 须为 papers/ 内的有效目录。')
    db_path = know_layer.default_db_path()
    if action == 'status':
        return prep_papers.prep_status(folder, db_path=db_path)
    if action == 'sync':
        return know_layer.sync_papers(papers_dir=PAPERS, db_path=db_path)
    if action == 'prep':
        step = args.get('step', 'all')
        llm_verify = bool(args.get('llm_verify', False))
        dry_run = bool(args.get('dry_run', False))
        try:
            res = prep_papers.run_paper_prep(folder, step=step, llm_verify=llm_verify, dry_run=dry_run)
        except (FileNotFoundError, RuntimeError) as exc:
            raise ValueError(str(exc)) from exc
        synced = know_layer.sync_papers(papers_dir=PAPERS, db_path=db_path)
        return res | dict(sync=synced)
    raise ValueError('prep.action 须为 status、sync 或 prep。')


def process(db, op, args, question=None, prompt=None):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, kind TEXT, locator TEXT,
          url TEXT, content TEXT, captured TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS paper_locator ON sources(locator) WHERE kind='paper';
        CREATE TABLE IF NOT EXISTS versions(version INTEGER PRIMARY KEY, state TEXT,
          committed TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS checkpoints(version INTEGER PRIMARY KEY, source_id INTEGER);
        CREATE TABLE IF NOT EXISTS source_layout(id INTEGER PRIMARY KEY, text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS source_superscripts(id INTEGER PRIMARY KEY, marks TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS review_requests(request_id TEXT PRIMARY KEY, version INTEGER);
        CREATE TABLE IF NOT EXISTS review_journal(request_id TEXT PRIMARY KEY, version INTEGER,
          state TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS source_links(id INTEGER PRIMARY KEY, linked INTEGER);
        CREATE INDEX IF NOT EXISTS unlinked ON source_links(id) WHERE linked IS NULL;
        CREATE TABLE IF NOT EXISTS research_topic(id INTEGER PRIMARY KEY, question TEXT);
        CREATE TABLE IF NOT EXISTS user_prompts(id INTEGER PRIMARY KEY, message_id TEXT UNIQUE NOT NULL, text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS topic_revisions(id INTEGER PRIMARY KEY, version INTEGER, text TEXT,
          recorded TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS revision_prompts(revision_id INTEGER PRIMARY KEY, prompt_id INTEGER NOT NULL);
    ''')
    # Record actual user turns before the first commit, independently of failed tool transactions.
    if prompt and op in ('recall', 'commit', 'know', 'prep', 'paper', 'capture_prompt'):
        if (not isinstance(prompt.get('id'), str) or not prompt['id'] or not isinstance(prompt.get('text'), str)
                or not prompt['text'].strip() or '\x00' in prompt['text']):
            raise ValueError('无效的用户问题。')
        db.execute('INSERT OR IGNORE INTO user_prompts(message_id,text) VALUES (?,?)', (prompt['id'], prompt['text']))
        db.commit()
        if op == 'capture_prompt':
            return dict(captured=True)
    db.execute('BEGIN' if op in ('recall', 'audit', 'resume') else 'BEGIN IMMEDIATE')
    if op == 'know':
        return know_op(db, args)
    if op == 'prep':
        return prep_op(args)
    if op == 'paper':
        read_errors = (OSError, UnicodeError)
        if str(args.get('file', '')).lower().endswith('.pdf'):
            from pypdf.errors import PyPdfError
            read_errors += (PyPdfError,)
        try:
            return paper(db, args)
        except read_errors as exc:
            raise ValueError('无法读取材料，请检查访问权限、PDF 完整性及加密状态，或文本 UTF-8 编码。') from exc
    if op == 'search':
        return search(db, args)
    if op == 'review_checkpoint':
        rid = args.get('request_id')
        target = args.get('version')
        if not isinstance(rid, str) or not rid or type(target) is not int or target < 1:
            raise ValueError('review_checkpoint 缺少有效 request_id 或 version。')
        if 'state' in args:
            if not db.execute('SELECT 1 FROM review_requests WHERE request_id=? AND version=?', (rid, target)).fetchone():
                raise ValueError('复查请求或版本不匹配。')
            saved = db.execute('SELECT state FROM review_journal WHERE request_id=? AND version=?', (rid, target)).fetchone()
            if not saved:
                raise ValueError('没有深度复查断点。')
            prior = json.loads(saved[0])
            calls = prior.get('calls')
            if prior.get('done') or type(calls) is not int or args.get('expected_calls') != calls:
                raise ValueError('复查进度已变化或缺少预算记录。')
            pool = args['state'].get('candidates')
            if (not prior.get('question_sha256') or not isinstance(pool, dict)
                    or not prior['candidates'].items() <= pool.items()
                    or any(k not in ('C0', 'C1', 'C2', 'C3') or not isinstance(v, str) or not v.strip()
                           for k, v in pool.items())):
                raise ValueError('断点缺少原问题或候选已变化，不能覆盖既有回答。')
            if args.get('reserve'):
                if calls >= 8:
                    raise ValueError('深度复查累计调用预算耗尽。')
                calls += 1
            state = args['state'] | {'calls': calls, 'question_sha256': prior['question_sha256']}
            validate_review_progress(prior, state, bool(args.get('reserve')))
            db.execute('INSERT INTO review_journal(request_id, version, state, updated) VALUES (?,?,?,CURRENT_TIMESTAMP) '
                        'ON CONFLICT(request_id) DO UPDATE SET state=excluded.state, updated=CURRENT_TIMESTAMP',
                       (rid, target, json.dumps(state, ensure_ascii=False, separators=(',', ':'))))
            return dict(saved=True, calls=calls)
        row = db.execute('SELECT state FROM review_journal WHERE request_id=? AND version=?', (rid, target)).fetchone()
        return dict(state=json.loads(row['state']) if row else None)
    if op == 'recall':
        if 'change_offset' in args and set(args) != {'version', 'change_offset'}:
            raise ValueError('变更分页仅可配固定 version 和 change_offset。')
        if {'comparison_offset', 'comparison_compact'} & args.keys() and (
                set(args) - {'comparison_compact'} != {'version', 'comparison_offset'}
                or type(args.get('comparison_compact', False)) is not bool):
            raise ValueError('比较分页须配固定 version、comparison_offset 和可选布尔值 comparison_compact。')
        if {'unlinked_after', 'observation_id', 'prompt_id', 'offset', 'length'} & args.keys():
            return read_subset(db, args)
        if (args and 'version' not in args or 'part_size' in args and 'part' not in args
                or 'match_offset' in args and 'query' not in args and not args.get('opposing_only')
                or 'evidence_id' in args and ('part' in args or 'query' in args or 'opposing_only' in args)
                or ('query' in args or 'opposing_only' in args) and 'part' in args):
            raise ValueError('分段、检索或单条证据须固定 version 并分别读取。')
    if op in ('audit', 'review') or (op == 'recall' and 'version' in args):
        target = args.get('version')
        if type(target) is not int or not 1 <= target < 2**63 or 'observation_id' in args:
            raise ValueError('请单独指定从 1 开始的历史版本号。')
        row = db.execute('SELECT state FROM versions WHERE version=?', (target,)).fetchone()
        if not row:
            raise ValueError('当前会话没有该版本。')
        snapshot = json.loads(row['state'])
        if op == 'audit':
            return dict(checked_version=target, **citation_check(db, snapshot, args['text']))
        if op == 'review':
            return review_packet(db, snapshot, args)
        current = db.execute('SELECT MAX(version) FROM versions').fetchone()[0]
        if 'change_offset' in args:
            prior = db.execute('SELECT state FROM versions WHERE version=?', (target - 1,)).fetchone()
            if not prior:
                raise ValueError('当前会话没有相邻前一版，请从版本 2 开始。')
            return dict(previous_version=target-1, snapshot_version=target, current_version=current,
                        **version_changes(json.loads(prior[0]), snapshot, args['change_offset']))
        if 'comparison_offset' in args:
            return dict(snapshot_version=target, current_version=current,
                        **comparison_page(db, snapshot, args['comparison_offset'], compact=args.get('comparison_compact', False)))
        return dict(snapshot_version=target, current_version=current, **state_view(snapshot, args))
    last = db.execute('SELECT version,state FROM versions ORDER BY version DESC LIMIT 1').fetchone()
    version, state = (last[0], json.loads(last[1])) if last else (0, None)
    if op == 'resume':
        return dict(version=version, progress=progress(state), **recovery(db, version))
    if op == 'recall':
        rows = db.execute("SELECT 'O'||id AS observation_id,kind,locator,url FROM sources "
                          'ORDER BY id DESC LIMIT 30')
        latest = []
        size = 0
        for row in rows:
            size += len(row['locator']) + len(row['url']) + 100
            if size > 6500:
                break
            latest.append(dict(row))
        result = dict(base_version=version, latest_sources=latest, recovery=recovery(db, version), **state_view(state, args))
        if result.get('partial') and state['evidence']:
            result['comparison_start'] = dict(version=version, comparison_offset=0)
        if state and not result.get('partial'):
            result['comparison'] = comparison_view(db, state)
            examples = []
            for e in state['evidence'][-4:]:
                quote = ' '.join(e['quote'].split())
                if (e['url'] or not 0 < len(quote) <= 180 or re.search(r'[“”"]|\[E\d', quote)
                        or measurements.legacy_anchor(e['locator']) or e['id'] in result['comparison']['needs_recheck']):
                    continue
                examples.append(f'“{quote}”[{e["id"]}]')
            if examples:
                result['citation_examples'] = examples
        return result
    if op != 'commit':
        raise ValueError('未知操作。')
    research = ichnia()
    # Upstream only calls .get(oid); avoid reloading every unused PDF page on each commit.
    class Observations(dict):
        def get(self, oid):
            if oid not in self:
                row = observation(db, oid)
                if row:
                    if re.search(r'\.pdf p\.\d+ chars ', row['locator'], re.I):
                        layout = db.execute('SELECT text FROM source_layout WHERE id=?', (oid[1:],)).fetchone()
                        row['layout_text'] = layout[0] if layout else None
                    self[oid] = row | {'request': row['url']}
            return super().get(oid)
    observations = Observations()
    runtime = SimpleNamespace(_research_state=state, _research_version=version,
                              _research_observations=observations)
    try:
        merged = validate_delta(research, runtime, args)
    except ValueError as exc:
        # Upstream permits an empty quote. Here that suggestion would cause another rejection.
        if 'or empty quote' in str(exc):
            raise ValueError(str(exc).replace('or empty quote', '(non-empty quote required)')) from exc
        raise
    previous = {e['id']: e for e in (state or {}).get('evidence', [])}
    for evidence in merged['evidence']:
        source = observations[evidence['observation_id']]
        if not re.fullmatch(r'E[1-9][0-9]*', evidence['id']):
            raise ValueError('证据编号必须使用 E1、E2 等格式。')
        if not evidence['quote'].strip() or not evidence['claim'].strip():
            raise ValueError(evidence['id'] + ': 请提供主张和非空原文引文。')
        if (evidence['url'], evidence['locator']) != (source['url'], source['locator']):
            raise ValueError(evidence['id'] + ': url 和 locator 须与该来源返回值完全一致。')
        if evidence != previous.get(evidence['id']) and not contains_quote(source['content'], evidence['quote']):
            raise ValueError(evidence['id'] + ': 引文不能截断数值或遗漏正负号，请复制完整数字及相邻原文。')
    if state:
        prior_links = measurements.opposing_links(state)
        removed_links = prior_links - measurements.opposing_links(merged)
        changed = {eid for eid, _, _ in removed_links}
        new = {e['id']: e for e in merged['evidence']}
        changed.update(eid for eid, _, _ in prior_links if eid not in new or any(
            previous[eid][k] != new[eid][k] for k in ('observation_id', 'quote')))
        explained = {eid for r in merged['investigated'] if r not in state['investigated'] and re.search(r'\w', REFERENCE.sub('', r['outcome']))
                     for eid in REFERENCE.findall(r['outcome'])}
        if changed - explained:
            raise ValueError('撤回或更换反证须在 investigated.add 的 outcome 中写明 [E编号] 和原因：'
                             + ','.join(sorted(changed - explained)))
        check_comparison_updates(state, merged, explained)
    if (merged['answer_status'] == 'ready' and not REFERENCE.search(merged['draft_answer'])
            and (not state or state['answer_status'] != 'ready' or state['draft_answer'] != merged['draft_answer'])):
        raise ValueError('标为 ready 前须在 draft_answer 中引用已提交的 [E编号]；证据不足请保持 not_ready。')
    if re.search(r'\[E[0-9]', merged['draft_answer']):
        report = citation_check(db, merged, merged['draft_answer'])
        if report['issues']:
            raise ValueError('draft_answer：' + '；'.join(report['issues']))
        if merged['answer_status'] == 'ready' and report['missing_opposing']:
            raise ValueError('ready 草稿须回应全部已标反证：' + ','.join(report['missing_opposing']))
    db.execute('INSERT INTO versions(version,state) VALUES (?,?)', (version+1, research.text(merged)))
    remember_revision(db, version+1, question)
    db.executemany('UPDATE source_links SET linked=? WHERE id=? AND linked IS NULL',
                   [(version+1, e['observation_id'][1:]) for e in merged['evidence']])
    db.execute('INSERT INTO checkpoints SELECT ?,COALESCE(MAX(id),0) FROM sources', (version+1,))
    return dict(committed=True, base_version=version+1, evidence_count=len(merged['evidence']))


def remember_revision(db, version, question):
    first = db.execute('SELECT text FROM user_prompts ORDER BY id LIMIT 1').fetchone()
    latest = db.execute('SELECT id,text FROM user_prompts ORDER BY id DESC LIMIT 1').fetchone()
    if isinstance(question, dict):
        # The plugin may carry an ID across compaction. Never accept summary text
        # or a pointer to a different (possibly superseded) user constraint.
        if not latest or question != {'prompt_id': latest[0]}:
            raise ValueError('压缩后用户问题记录已变化，请重新确认约束。')
        question = latest[1]
    current = question.strip() if isinstance(question, str) else ''
    original = first[0].strip() if first else current
    if version == 1 and original:
        db.execute('INSERT OR IGNORE INTO research_topic VALUES (1,?)',
                   (original if len(original) <= 1500 else original[:1499] + '…',))
    if not current:
        return
    previous = db.execute('SELECT COALESCE(u.text,r.text) FROM topic_revisions r '
                          'LEFT JOIN revision_prompts p ON p.revision_id=r.id '
                          'LEFT JOIN user_prompts u ON u.id=p.prompt_id ORDER BY r.id DESC LIMIT 1').fetchone()
    initial = db.execute('SELECT question FROM research_topic WHERE id=1').fetchone()
    # On an upgraded database, the first captured prompt can itself be a
    # revision. Only use its full text if it matches the stored topic preview.
    preview = original if len(original) <= 1500 else original[:1499] + '…'
    baseline = original if first and initial and initial[0] == preview else (initial[0] if initial else None)
    if current == (previous[0].strip() if previous else baseline):
        return
    rev = db.execute('INSERT INTO topic_revisions(version, text) VALUES (?,?)',
                     (version, current if len(current) <= 600 else current[:599] + '…'))
    if latest and latest[1].strip() == current:
        db.execute('INSERT INTO revision_prompts VALUES (?,?)', (rev.lastrowid, latest[0]))


def handle(request):
    if request['op'] in ('schema', 'bootstrap'):
        schema = ichnia().definition()['function']['parameters']
        unbound_schema = dict(type='string', minLength=1, maxLength=200,
                              description='含数字的结果无法可靠绑定时说明原因，同时在 next_checks 写带对应编号的任务，如 [E1] 核对表头单位。不能与 measurement 同用。')
        role_schema = dict(type='string', enum=['primary_study', 'review_citation', 'duplicate_report', 'unspecified'],
                           description='可选：区分原始实验研究 primary_study、综述转引 review_citation、疑似重复报告 duplicate_report 或未确认 unspecified。')
        for op in ('add', 'update'):
            props = schema['properties']['patch']['properties']['evidence']['properties'][op]['items']['properties']
            props['measurement'] = measurements.SCHEMA
            props['unbound_reason'] = unbound_schema
            props['study_role'] = role_schema
        # uv's ephemeral environment disappears on exit. Only stdlib-only operations use the base interpreter.
        return dict(schema=schema, python=getattr(sys, '_base_executable', None)) if request['op'] == 'bootstrap' else schema
    if request['op'] == 'select':
        return select_review(**request['args'])
    session = request['session']
    if not re.fullmatch(r'ses_[a-zA-Z0-9_-]{1,128}', session):
        raise ValueError('无效的会话编号。')
    directory = ROOT / '.research'
    directory.mkdir(exist_ok=True)
    path = directory / (session + '.sqlite3')
    if path.resolve() != path:
        raise ValueError('研究记录目录或文件不能是链接。')
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=15000')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=NORMAL')
    try:
        with db:
            return process(db, request['op'], request['args'], request.get('question'), request.get('prompt'))
    finally:
        db.close()


def failure_result(error):
    result = {'error': str(error)[:2500], 'committed': False}
    # validate_delta wraps the underlying error with the evidence ID for the tool.
    if isinstance(error.__cause__, measurements.LabelMismatch):
        result['label_issues'] = error.__cause__.issues
    return result


if __name__ == '__main__':
    try:
        result = handle(json.load(sys.stdin))
    except (TypeError, ValueError) as error:
        result = failure_result(error)
    print(json.dumps(result, ensure_ascii=False))
