"""One local request per process. Only the reader and search hook create observations."""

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
    return dict(row) if row else None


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
            expected = re.search(r'\.pdf p\.(\d+)(?: layout)? chars \d+-\d+$', item['locator'], re.I)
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


def opposing_ids(state):
    ids = {eid for c in state['candidates'] for eid in c['contradicts']}
    ids.update(eid for r in state['requirements'] if r['status'] == 'contradicted' for eid in r['evidence'])
    return ids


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
                wide_gap=bool(loc[2] and re.search(r'[ \t]{4,}', source['content'][left:right+1])))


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

    pairs = re.findall(r'(?:“([^“”]*)”|"([^"]*)")(?:[^\S\r\n]*\[(E[1-9][0-9]*)\])?', text)
    if text.count('“') + text.count('”') + text.count('"') != 2 * len(pairs):
        issues.append('有未配对或嵌套的双引号，无法判断引文边界。')
    unlinked = sum(not eid for _, _, eid in pairs)
    if unlinked:
        issues.append(f'{unlinked} 处双引号文字缺少紧随其后的 [E编号]。编号放在同一行右引号之后，如 “原文”[E1]。待核说法和标题请去掉双引号。')
    matched = 0
    for index, (curly, straight, eid) in enumerate(pairs, 1):
        if not eid:
            continue
        if eid in evidence and contains_quote(evidence[eid]['quote'], curly or straight):
            matched += 1
        else:
            issues.append(f'第 {index} 处引文：未在 {eid} 的已提交引文中连续匹配。')
    review = review_lines(text, evidence, issues)
    for eid, location in positions.items():
        if location['matches'] > 1 or location['wide_gap']:
            review.append(f'{eid}：原文重复或跨过版面空白，请核对物理页、表头和栏位。')
    if snippets and not re.search(r'检索片段|检索摘要|搜索片段|搜索摘要|snippet', text, re.I):
        review.append('有检索片段未明确标注，不能作为全文证据。')
    missing = sorted(opposing_ids(state).difference(ids))
    if missing:
        review.insert(0, '未引用反证 ' + ','.join(missing[:8]) + '，需判断是否影响结论。')
    comparison = measurements.compare(state)
    if comparison['companion_disagreements']:
        review.insert(0, 'PDF 与配套 Markdown 的结构化数值不一致，请以原 PDF 为准并保留冲突记录。')
    elif comparison['possible_disagreements']:
        review.insert(0, '同指标、同条件的结构化记录存在差异；保留双方数据并回查原页。')
    if comparison['non_comparable_matrices']:
        review.append('同分析物在不同样品基质下有记录，直接排名或合并前需分层比较。')
    elif comparison.get('non_comparable_strata'):
        review.append('同对象与指标在不同实验条件/数据集/队列下有记录，直接排名或合并前需分层比较。')
    if comparison['unit_mismatches']:
        review.append('同分析物与指标存在不同单位（如摩尔浓度与质量浓度），换算前不可直接比较数值大小。')
    cited_reviews = [eid for eid in comparison['review_citations'] if eid in ids]
    if cited_reviews and not re.search(r'综述|转引|二次引用|review', text, re.I):
        review.insert(0, '引用了综述转引证据 ' + ','.join(cited_reviews[:6]) + '，不能当作独立原始实验重复计数。')
    cited_dups = [eid for eid in comparison['duplicate_reports'] if eid in ids]
    if cited_dups and not re.search(r'重复|同源|同一研究|副本|duplicate', text, re.I):
        review.insert(0, '引用了疑似重复报告证据 ' + ','.join(cited_dups[:6]) + '，请说明同源关系避免重复计数。')
    if any(len(set(group).intersection(ids)) > 1 for group in comparison['shared_doi_groups']):
        review.insert(0, '多条引文或链接出现同一 DOI，需追查原始研究，避免重复计数。')
    unbound = []
    unbound_no_reason = []
    inferred_ids = []
    for eid in ids:
        if eid not in evidence:
            continue
        e = evidence[eid]
        if 'measurement' not in e and NUMBER.search(e['quote']):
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
    return dict(status=status, citation_ids=ids, matched_quotes=matched, unlinked_quotes=unlinked, snippet_ids=snippets,
                issues=issues, review_flags=review[:10], missing_opposing=missing,
                numeric_unbound=unbound, unbound_without_reason=unbound_no_reason,
                inferred_measurements=inferred_ids, comparison=comparison, verification_passed=False, positions=positions,
                scope='核对编号、双引号直接引文及单证据行的单一 p.N/第N页标注。review_flags 为人工复核提示，不判断推论。')


def quote_pattern(excerpt):
    # Do not accept “3%” as a quote of “13%”, “0.3%” or “−3%”.
    left = r'(?<![\d+−-])(?<!\d[.,])' if excerpt[0].isdigit() else ''
    right = r'(?!\d|[.,]\d|[eE][+-]?\d)' if excerpt[-1].isdigit() else ''
    return re.compile(left + re.escape(excerpt) + right)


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
        matches = []
        for e in state['evidence']:
            if opposing_only and e['id'] not in opposing:
                continue
            if needle:
                haystack = json.dumps(e, ensure_ascii=False).lower()
                if needle not in haystack:
                    continue
            matches.append(e | {'opposing': e['id'] in opposing})
        return dict(matches=matches[:15], total_matches=len(matches), truncated=len(matches) > 15)
    raw = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
    width = args.get('part_size', STATE_CHARS)
    if type(width) is not int or not 1 <= width <= STATE_CHARS:
        raise ValueError('part_size 超出范围。')
    if len(raw) <= width and 'part' not in args:
        return dict(state=state)
    count = (len(raw) + width - 1) // width
    if 'part' not in args:
        return dict(state=progress(state), partial=True, parts=count,
                    next='这里只是索引。用 version 和 part=1 至 parts 分段回读完整快照；按顺序连接 state_json。')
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
    revisions = [dict(version=r[0], text=r[1]) for r in db.execute(
        'SELECT version, text FROM topic_revisions ORDER BY id DESC LIMIT 5').fetchall()][::-1]
    return dict(sources=total, since_commit=total-mark[0] if mark else None if version else total,
                original_question=question[0] if question else None,
                user_revisions=revisions,
                tracked_from=first, unlinked_count=unlinked, unlinked_preview=[f'O{r[0]}' for r in ids])


def read_subset(db, args):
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
        row.update(content=text[start:end], offset=start, next_offset=end if end < len(text) else None,
                   total_chars=len(text))
    return {'observation_id': oid, **row}


def review_packet(db, state, args):
    """Compare only the recorded answer and a distinct, citation-checked draft of the same version."""
    answer = args['text']
    check = citation_check(db, state, answer)
    if check['status'] != 'matched':
        raise ValueError('先更正原回答的编号或引文，再进行独立复查。')
    candidates = {'C0': answer}
    draft = state['draft_answer']
    if draft.strip() and draft.strip() != answer.strip():
        draft_check = citation_check(db, state, draft)
        if draft_check['status'] == 'matched' and not draft_check['missing_opposing']:
            candidates['C1'] = draft
    packet = dict(question=args['question'], candidates=candidates,
                  evidence=state['evidence'], requirements=state['requirements'],
                  conflicts=state['conflicts'], blockers=state['blockers'], next_checks=state['next_checks'],
                  review_flags=check['review_flags'], comparison=check['comparison'],
                  missing_opposing=check['missing_opposing'], numeric_unbound=check['numeric_unbound'])
    if len(json.dumps(packet, ensure_ascii=False)) > 16000:
        raise ValueError('复查材料超过 16000 字符，未截断证据或请求模型。请分题复核。')
    inserted = db.execute('INSERT OR IGNORE INTO review_requests VALUES (?,?)',
                          (args['request_id'], args['version']))
    if not inserted.rowcount:
        saved = db.execute('SELECT state FROM review_journal WHERE request_id=? AND version=?',
                           (args['request_id'], args['version'])).fetchone()
        if saved:
            journal = json.loads(saved['state'])
            if not journal.get('done'):
                packet['journal'] = journal
                return packet
        raise ValueError('本轮独立复查预算已用完，不重复请求。')
    return packet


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
    previous = {e['id'] for e in (runtime._research_state or {}).get('evidence', []) if 'measurement' in e}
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
        elif row['id'] in previous:
            raise ValueError(row['id'] + ': 更新时请保留 measurement；需撤回时显式删除旧记录。')
    merged = research.validate_full(dict(base_version=args['base_version'], state=data), runtime)
    for row in merged['evidence']:
        if row['id'] in study_roles:
            row['study_role'] = study_roles[row['id']]
        if row['id'] in unbound_reasons:
            row['unbound_reason'] = unbound_reasons[row['id']]
        if row['id'] in bound:
            row['measurement'] = bound[row['id']]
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


def process(db, op, args, question=None):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, kind TEXT, locator TEXT,
          url TEXT, content TEXT, captured TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS versions(version INTEGER PRIMARY KEY, state TEXT,
          committed TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS checkpoints(version INTEGER PRIMARY KEY, source_id INTEGER);
        CREATE TABLE IF NOT EXISTS review_requests(request_id TEXT PRIMARY KEY, version INTEGER);
        CREATE TABLE IF NOT EXISTS review_journal(request_id TEXT PRIMARY KEY, version INTEGER,
          state TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS source_links(id INTEGER PRIMARY KEY, linked INTEGER);
        CREATE INDEX IF NOT EXISTS unlinked ON source_links(id) WHERE linked IS NULL;
        CREATE TABLE IF NOT EXISTS research_topic(id INTEGER PRIMARY KEY, question TEXT);
        CREATE TABLE IF NOT EXISTS topic_revisions(id INTEGER PRIMARY KEY, version INTEGER, text TEXT,
          recorded TEXT DEFAULT CURRENT_TIMESTAMP);
    ''')
    db.execute('BEGIN' if op in ('recall', 'audit', 'resume') else 'BEGIN IMMEDIATE')
    if op == 'know':
        return know_op(db, args)
    if op == 'prep':
        return prep_op(args)
    if op == 'paper':
        from pypdf.errors import PyPdfError
        try:
            return paper(db, args)
        except (OSError, PyPdfError, UnicodeError) as exc:
            raise ValueError('无法读取材料，请检查访问权限、PDF 完整性及加密状态，或文本 UTF-8 编码。') from exc
    if op == 'search':
        return search(db, args)
    if op == 'review_checkpoint':
        rid = args.get('request_id')
        target = args.get('version')
        if not isinstance(rid, str) or not rid or type(target) is not int or target < 1:
            raise ValueError('review_checkpoint 缺少有效 request_id 或 version。')
        if 'state' in args:
            db.execute('INSERT INTO review_journal(request_id, version, state, updated) VALUES (?,?,?,CURRENT_TIMESTAMP) '
                       'ON CONFLICT(request_id) DO UPDATE SET state=excluded.state, updated=CURRENT_TIMESTAMP',
                       (rid, target, json.dumps(args['state'], ensure_ascii=False, separators=(',', ':'))))
            return dict(saved=True)
        row = db.execute('SELECT state FROM review_journal WHERE request_id=? AND version=?', (rid, target)).fetchone()
        return dict(state=json.loads(row['state']) if row else None)
    if op == 'recall':
        if {'unlinked_after', 'observation_id', 'offset', 'length'} & args.keys():
            return read_subset(db, args)
        if (args and 'version' not in args or 'part_size' in args and 'part' not in args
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
        if state and not result.get('partial'):
            result['comparison'] = measurements.compare(state)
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
    for evidence in merged['evidence']:
        source = observations[evidence['observation_id']]
        if not re.fullmatch(r'E[1-9][0-9]*', evidence['id']):
            raise ValueError('证据编号必须使用 E1、E2 等格式。')
        if not evidence['quote'].strip() or not evidence['claim'].strip():
            raise ValueError(evidence['id'] + ': 请提供主张和非空原文引文。')
        if (evidence['url'], evidence['locator']) != (source['url'], source['locator']):
            raise ValueError(evidence['id'] + ': url 和 locator 须与该来源返回值完全一致。')
        if not contains_quote(source['content'], evidence['quote']):
            raise ValueError(evidence['id'] + ': 引文不能截断数值或遗漏正负号，请复制完整数字及相邻原文。')
    if state:
        prior = opposing_ids(state)
        old = {e['id']: e for e in state['evidence'] if e['id'] in prior}
        remaining = opposing_ids(merged)
        new = {e['id']: e for e in merged['evidence'] if e['id'] in remaining}
        changed = {eid for eid, row in old.items() if eid not in new or any(
            row[k] != new[eid][k] for k in ('observation_id', 'quote'))}
        explained = {eid for r in merged['investigated'] if r not in state['investigated'] and REFERENCE.sub('', r['outcome']).strip()
                     for eid in REFERENCE.findall(r['outcome'])}
        if changed - explained:
            raise ValueError('撤回或更换反证须在 investigated.add 的 outcome 中写明 [E编号] 和原因：'
                             + ','.join(sorted(changed - explained)))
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
    if isinstance(question, str) and question.strip():
        q_clean = question.strip()
        if not version:
            db.execute('INSERT OR IGNORE INTO research_topic VALUES (1,?)',
                       (q_clean if len(q_clean) <= 1500 else q_clean[:1499] + '…',))
        else:
            orig = db.execute('SELECT question FROM research_topic WHERE id=1').fetchone()
            prev_rev = db.execute('SELECT text FROM topic_revisions ORDER BY id DESC LIMIT 1').fetchone()
            q_rev = q_clean if len(q_clean) <= 600 else q_clean[:599] + '…'
            if q_rev != (orig[0] if orig else None) and q_rev != (prev_rev[0] if prev_rev else None):
                db.execute('INSERT INTO topic_revisions(version, text) VALUES (?,?)', (version+1, q_rev))
    db.executemany('UPDATE source_links SET linked=? WHERE id=? AND linked IS NULL',
                   [(version+1, e['observation_id'][1:]) for e in merged['evidence']])
    db.execute('INSERT INTO checkpoints SELECT ?,COALESCE(MAX(id),0) FROM sources', (version+1,))
    return dict(committed=True, base_version=version+1, evidence_count=len(merged['evidence']))


def handle(request):
    if request['op'] in ('schema', 'bootstrap'):
        schema = ichnia().definition()['function']['parameters']
        unbound_schema = dict(type='string', minLength=1, maxLength=200,
                              description='可选：当含数字引文无法可靠绑定 measurement 时，简述原因（如跨栏、缺单位、表头不明），并同步写入 next_checks。不能与 measurement 同用。')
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
            return process(db, request['op'], request['args'], request.get('question'))
    finally:
        db.close()


if __name__ == '__main__':
    try:
        result = handle(json.load(sys.stdin))
    except (TypeError, ValueError) as error:
        result = {'error': str(error)[:2500], 'committed': False}
    print(json.dumps(result, ensure_ascii=False))
