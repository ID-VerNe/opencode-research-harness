"""Small, explicit evidence contracts. Never infer a table layout or study design."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import PurePosixPath
import re


FIELDS = ('condition', 'metric', 'value', 'unit', 'n', 'numerator', 'denominator',
          'error', 'level', 'low', 'high', 'range_low', 'range_high',
          'subject', 'context', 'setting',
          'analyte', 'matrix', 'method', 'concentration', 'control')
SCHEMA = dict(type='object', additionalProperties=False,
              description='可选：用于原文单行、连续多行正文（最多4行）或带表头的 Markdown 表格单元格。照录数值字符串、科学计数法和单位。无量纲指标（如 EF、R²、AUC、F1、p 值）unit 填 dimensionless；比例计算标 calculated_percent；模型推断标 inferred。通用分层可用 subject/context/setting，实验化学亦可用 analyte/matrix/concentration。',
              required=['condition', 'metric', 'value', 'unit', 'origin'],
              properties={k: dict(type='string', minLength=1, maxLength=100) for k in FIELDS} | {
                  'table_header': dict(type='string', minLength=1, maxLength=300),
                  'origin': dict(enum=['reported', 'calculated_percent', 'inferred'], type='string'),
                  'statistic': dict(enum=['mean', 'median', 'IQR', 'p_value', 'HR', 'OR', 'RR', 'AUC', 'R2', 'r'], type='string'),
                  'error_type': dict(enum=['SD', 'SE', 'unknown'], type='string'),
                  'comparator': dict(enum=['<', '<=', '>', '>=', '~', '≈'], type='string'),
                  'replicate_type': dict(enum=['independent', 'technical', 'biological', 'unspecified'], type='string')})

SUPERSCRIPTS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+')
SCI_EXP = r'(?:[Ee][+−-]?\d{1,3}|(?:\s*(?:×|x|\*|\\times)\s*)?10(?:\s*\^\s*\{?[+−-]?\d{1,3}\}?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]{1,4}|[+−-]\d{1,3}))'
NUM = r'[+−-]?(?:(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d{1,3})?)'
SCI_NUM = (r'[+−-]?(?:(?:\d+(?:\.\d+)?|\.\d+)(?:\s*(?:[Ee][+−-]?\d{1,3}|(?:×|x|\*|\\times)\s*10(?:\s*\^\s*\{?[+−-]?\d{1,3}\}?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]{1,4})))?'
           r'|10(?:\s*\^\s*\{?[+−-]?\d{1,3}\}?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]{1,4}))')

LABELS = {'mean': r'\bmean\b|均值|平均值', 'median': r'\bmedian\b|中位数',
          'SD': r'\b(?:SD|standard deviation)\b|标准差',
          'SE': r'\b(?:SEM?|standard error(?: of the mean)?)\b|标准误(?:差)?'}
EXTRA_STAT_LABELS = {
    'IQR': r'\bIQR\b|四分位距', 'p_value': r'(?i)\bp(?:-?value)?\b|P\s*值',
    'HR': r'\b(?:HR|hazard ratio)\b|风险比', 'OR': r'\b(?:OR|odds ratio)\b|比值比',
    'RR': r'\b(?:RR|relative risk|risk ratio)\b|相对危险度',
    'AUC': r'\b(?:AUC|AUROC)\b', 'R2': r'\bR(?:²|\^2|2)\b', 'r': r'\br\b|相关系数',
}
REPLICATE_LABELS = {
    'independent': r'\bindependent\b|独立重复|独立样本|独立实验',
    'biological': r'\bbiological\b|生物学重复',
    'technical': r'\btechnical\b|技术重复',
}
COMPARATOR_PATTERNS = {
    '<': r'<', '<=': r'(?:<=|≤)', '>': r'>', '>=': r'(?:>=|≥)', '~': r'[~∼]', '≈': r'≈',
}
STRONG = re.compile(r'充分证明|必然导致|适用于所有|毫无例外|完全排除|证明了因果|已经证伪|已证伪|普遍适用|导致|\b(?:causes?|proves?|always)\b', re.I)
UNIT_TOKENS = (r'%|％|a\.u\.|ppm|ppb|ppt|mmHg|mg/dL|IU/[mµμu]?L|U/L|tok/s|FLOPs|[MGk]?bps|BLEU|'
               r'copies/[mµμu]?L|CFU/[mµμu]?L|cells/[mµμu]?L|particles/[mµμu]?L|'
               r'[kMG]?eV\b|[kMG]?Pa\b|[mµμu]?[VA]\b|Ω|dB\b|[fpnuµμmk]?s\b|[fpnuµμmk]?m\b|'
               r'[fpnuµμmkM]?M\b|[fpnuµμmkM]?(?:mol|g|L|Hz|W)(?:(?:/|\s+)[mµμu]?L(?:⁻¹|\^-1)?)?|'
               r'cm(?:⁻¹|\^-1)|min\b|h\b|K\b|°C|℃|days?\b|weeks?\b|months?\b|years?\b')
QUANTITY = re.compile(rf'({NUM})\s*(%|％|[fpnuµμmkM]?(?:mol|g|L|M|m|s|Hz|W)(?:/[mµμu]?L)?)(?![a-zA-Z/])')
DOI = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+', re.I)
CITATION_NUM = re.compile(r'(?:\b(?:Fig\.?|Figure|Table|Eq\.?|Ref\.?)\s*\d+[A-Za-z]?\b|\[\d+(?:\s*[-–,]\s*\d+)*\]|\(\s*(?:19|20)\d{2}\s*\))', re.I)


def labels(text):
    return {k for k, pattern in LABELS.items() if re.search(pattern, text, re.I)}


def number(s):
    s_norm = ' '.join(s.strip().split())
    # Allow optional LaTeX inline $...$ wrapper when copied verbatim from companion Markdown.
    s_core = s_norm[1:-1].strip() if len(s_norm) >= 2 and s_norm[0] == '$' and s_norm[-1] == '$' else s_norm
    if re.fullmatch(NUM, s_core):
        return Decimal(s_core.replace('−', '-'))
    # Match a × 10^b or bare 10^b across ASCII, Unicode superscripts, pypdf plain-text (10-13 / 10−13),
    # LaTeX (\times 10^{-13}), and HTML (10<sup>-13</sup>).
    exp_pat = r'(?:\s*\^\s*\{?([+−-]?\d{1,3})\}?|([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]{1,4})|<sup>\s*([+−-]?\d{1,3})\s*</sup>|\s*([+−-]\d{1,3}))'
    mul_pat = r'(?:×|✕|x|\*|·|⋅|\\times)'
    m = re.fullmatch(rf'([+−-]?(?:\d+(?:\.\d+)?|\.\d+))\s*{mul_pat}\s*10{exp_pat}', s_core)
    if m:
        mantissa = Decimal(m[1].replace('−', '-'))
        raw_exp = m[2] or (m[3].translate(SUPERSCRIPTS) if m[3] else None) or m[4] or m[5]
        return mantissa * (Decimal(10) ** int(raw_exp.replace('−', '-')))
    m = re.fullmatch(rf'([+−-]?)10{exp_pat}', s_core)
    if m:
        sign = -1 if m[1] in ('-', '−') else 1
        raw_exp = m[2] or (m[3].translate(SUPERSCRIPTS) if m[3] else None) or m[4] or m[5]
        return Decimal(sign) * (Decimal(10) ** int(raw_exp.replace('−', '-')))
    raise ValueError('请照录十进制数字或科学计数法（如 3.20、1.2e-13、1.2 × 10⁻¹³、1.2 × 10-13、10^-15）。')


def literal(s):
    return r'(?<![A-Za-z0-9_])' + re.escape(s) + r'(?![A-Za-z0-9_])'


def split_pipe_row(line):
    stripped = line.strip()
    if stripped.startswith('|'):
        stripped = stripped[1:]
    if stripped.endswith('|'):
        stripped = stripped[:-1]
    return [' '.join(c.split()) for c in stripped.split('|')]


def match_table_cell(source, quote, header, metric):
    if '|' not in header or '|' not in quote:
        raise ValueError('table_header 仅用于含 | 分隔的 Markdown 表格行。')
    lines = source['content'].splitlines()
    h_norm = ' '.join(header.split())
    q_norm = ' '.join(quote.split())
    h_indices = [i for i, line in enumerate(lines) if ' '.join(line.split()) == h_norm]
    r_indices = [i for i, line in enumerate(lines) if ' '.join(line.split()) == q_norm]
    pair = None
    for hi in h_indices:
        for ri in r_indices:
            if hi < ri and all('|' in lines[k] for k in range(hi + 1, ri)):
                pair = (hi, ri)
                break
        if pair:
            break
    if not pair:
        raise ValueError('table_header 须位于同一来源的连续表格上方，且数据行须逐行精确匹配。')
    h_cells = split_pipe_row(lines[pair[0]])
    r_cells = split_pipe_row(lines[pair[1]])
    if len(h_cells) < 2 or len(h_cells) != len(r_cells):
        raise ValueError('表头与数据行列数不一致，无法安全绑定单元格。')
    metric_cols = [idx for idx, cell in enumerate(h_cells) if re.search(literal(metric), cell)]
    if len(metric_cols) != 1:
        raise ValueError(f'metric "{metric}" 须在 table_header 中唯一匹配一列。')
    col = metric_cols[0]
    return h_cells[col], r_cells[col], r_cells


def match_source_span(source, q):
    anchor = re.compile(r'(?<![A-Za-z0-9_.+−-])' + re.escape(q) + r'(?![A-Za-z0-9/·⁻¹²³^-]|[.,]\d)')
    lines = source['content'].splitlines()
    if any(anchor.search(' '.join(line.split())) for line in lines):
        if ' layout chars ' in source['locator'] and not any(
                anchor.search(' '.join(cell.split())) for line in lines for cell in re.split(r'\s{4,}', line)):
            raise ValueError('版面提取中数据跨越较宽空白，可能跨栏；请分列留证并核对原页。')
        return
    # Allow continuous 2–4 line prose wrap in non-layout plain PDF or Markdown text,
    # never across blank lines, pipe tables, wide-gap columns, or short label lines.
    if ' layout chars ' not in source['locator']:
        for width in (2, 3, 4):
            for idx in range(len(lines) - width + 1):
                window = lines[idx:idx + width]
                if any(not ln.strip() or '|' in ln or re.search(r'[ \t]{4,}', ln) for ln in window):
                    continue
                if any(len(re.sub(r'\s+', '', ln)) < 25 for ln in window[:-1]):
                    continue
                if anchor.search(' '.join(' '.join(window).split())):
                    return
    raise ValueError('统计绑定要求原文单行、连续正文（最多4行）或带表头的表格行；跨栏或跨页请拆证据并保留人工核对项。')


def unit_pattern(unit):
    if unit == 'dimensionless':
        return None
    if not re.fullmatch(r'[a-zA-Zµμ%％°℃Ω/·.\s⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺0-9^-]+', unit) or not re.search(r'[^0-9\s.]', unit):
        raise ValueError('请单独填写有效单位，无量纲指标填 dimensionless。')
    return re.escape(unit)


def header_has_unit(header_cell, unit):
    if unit == 'dimensionless':
        return False
    return bool(re.search(r'(?:[\(\[/]\s*|,\s*)' + re.escape(unit) + r'(?:\s*[\)\]]|$)', header_cell))


def validate(row, source):
    m = row['measurement']
    if (not isinstance(m, dict) or set(m) - SCHEMA['properties'].keys()
            or not set(SCHEMA['required']) <= m.keys()):
        raise ValueError('measurement 缺字段或含未知字段。')
    for k, v in m.items():
        max_len = 300 if k == 'table_header' else 100
        if (not isinstance(v, str) or not v.strip() or len(v) > max_len or v.strip() != v
                or v not in SCHEMA['properties'][k].get('enum', [v])):
            raise ValueError(f'measurement.{k} 格式错误。')

    origin = m['origin']
    calc = origin == 'calculated_percent'
    inferred = origin == 'inferred'
    expected_kind = 'inference' if (calc or inferred) else 'observed'
    if source['kind'] != 'paper' or row['kind'] != expected_kind:
        raise ValueError('只能用本地原文；作者报告用 observed，比例计算或模型推断用 inference。')

    table_mode = 'table_header' in m
    if table_mode:
        header_cell, target_cell, row_cells = match_table_cell(source, row['quote'], m['table_header'], m['metric'])
        q = target_cell
        context_text = ' | '.join(row_cells)
        full_text = header_cell + ' ' + context_text
    else:
        q = ' '.join(row['quote'].split())
        match_source_span(source, q)
        header_cell = ''
        context_text = q
        full_text = q

    # Reject explicit comparisons before consuming model-provided condition/metric.
    # Allow comparator symbols (<, <=, >, >=, ≤, ≥) only when comparator field is explicitly declared,
    # and ignore HTML <sup>/<sub> tags used in companion Markdown scientific notation.
    comp_chars = r'[;；。]|\.\s+[A-Za-z]|\b(?:versus|vs)\b' if 'comparator' in m else r'[;；。<>≤≥]|\.\s+[A-Za-z]|\b(?:versus|vs)\b'
    q_for_comp = re.sub(r'</?(?:sup|sub)>', '', q.rstrip('。'), flags=re.I)
    if re.search(comp_chars, q_for_comp, re.I):
        raise ValueError('请仅引用一个实验条件的数据；不等号需显式填入 comparator 字段。')

    for k in ('condition', 'metric'):
        if re.search(r'±|\bn\s*=|\d\s*/\s*\d|[<>≤≥]', m[k], re.I):
            raise ValueError(f'{k} 不应包含误差、样本量、不等号或分数。')

    if 'replicate_type' in m and m['replicate_type'] != 'unspecified':
        if not re.search(REPLICATE_LABELS[m['replicate_type']], full_text, re.I):
            raise ValueError(f'replicate_type={m["replicate_type"]} 须在原文中有明确重复类型标注，未写明请填 unspecified。')

    context_fields = ('condition', 'subject', 'context', 'setting', 'analyte', 'matrix', 'method', 'concentration', 'control')
    if table_mode:
        # Verify condition and optional context fields appear in the same table row.
        for k in context_fields:
            if k in m and not re.search(literal(m[k]), context_text):
                raise ValueError(f'{k} 必须在该表格行中出现。')
        # Consume any context fields that happen to sit inside the target cell.
        for k in context_fields:
            if k in m:
                q = re.sub(literal(m[k]), ' ', q, count=1)
        explicit = labels(target_cell) | labels(header_cell)
    else:
        explicit = labels(q)
        for k in ('condition', 'metric'):
            q, count = re.subn(literal(m[k]), ' ', q)
            if count < 1:
                raise ValueError(f'{k} 必须在该条原文中出现。')
        for k in context_fields[1:]:
            if k in m:
                if re.search(r'±|\bn\s*=', m[k], re.I):
                    raise ValueError(f'{k} 不应包含误差或样本量。')
                if re.search(literal(m[k]), context_text):
                    q = re.sub(literal(m[k]), ' ', q)
                else:
                    raise ValueError(f'{k} 必须在该条原文中出现。')

    if inferred:
        # Inferred values still require valid numeric/unit syntax and provenance,
        # without pretending the inferred value literally appeared verbatim.
        number(m['value'])
        unit_pattern(m['unit'])
        return

    stat = m.get('statistic')
    if stat in EXTRA_STAT_LABELS and not re.search(EXTRA_STAT_LABELS[stat], full_text):
        raise ValueError(f'statistic={stat} 须在原文中有显式统计量标注。')
    expected = {m[k] for k in ('statistic', 'error_type') if k in m and m[k] in LABELS} - {'unknown'}
    if explicit != expected or (not table_mode and labels(q) != expected):
        raise ValueError('均值、中位数、SD、SE 必须与原文显式标签一致，不能从 ± 猜测。')

    if 'n' in m:
        if not re.fullmatch('[1-9][0-9]*', m['n']):
            raise ValueError('样本量 n 须为正整数。')
        q, count = re.subn(r'(?i)\bn\s*=\s*' + m['n'] + r'(?!\d|[.,]\d)', '', q)
        if count != 1:
            if not (table_mode and re.search(r'(?i)\bn\s*=\s*' + m['n'] + r'(?!\d|[.,]\d)', context_text)):
                raise ValueError('n 与原文不符。')

    if {'low', 'high', 'level'} & m.keys():
        if not {'low', 'high', 'level'} <= m.keys() or calc:
            raise ValueError('置信区间须同时给出 level、low、high。')
        if not 0 < number(m['level']) < 100 or number(m['low']) > number(m['high']):
            raise ValueError('置信度或区间端点错误。')
        pattern = (r'(?<![\d.])' + re.escape(m['level']) + r'\s*%\s*(?:CI|置信区间)\s*[:：]?\s*\[\s*'
                   + re.escape(m['low']) + r'\s*[,，]\s*' + re.escape(m['high']) + r'\s*\]')
        q, count = re.subn(pattern, '', q)
        if count != 1:
            raise ValueError('置信区间须照录原文，如 95% CI [1, 3]。')

    has_range = bool({'range_low', 'range_high'} & m.keys())
    if has_range:
        if not {'range_low', 'range_high'} <= m.keys() or calc or 'error' in m or 'comparator' in m:
            raise ValueError('范围值须同时给出 range_low 与 range_high，且不能与计算比例、± 误差或不等号混用。')
        r_low, r_high = number(m['range_low']), number(m['range_high'])
        if r_low > r_high:
            raise ValueError('range_low 不能大于 range_high。')
        u_pat = unit_pattern(m['unit'])
        sep = r'\s*(?:-|–|—|~|to|至)\s*'
        if u_pat is None:
            r_pat = r'(?<![\d.−+<-])' + re.escape(m['range_low']) + sep + re.escape(m['range_high']) + rf'(?!\s*(?:{UNIT_TOKENS}))'
        else:
            opt_u = rf'(?:\s*{u_pat})?'
            req_u = rf'\s*{u_pat}(?![a-zA-Z0-9/·⁻¹²³^-])'
            if table_mode and header_has_unit(header_cell, m['unit']):
                r_pat = r'(?<![\d.−+<-])' + re.escape(m['range_low']) + opt_u + sep + re.escape(m['range_high']) + opt_u + r'(?![a-zA-Z0-9/·⁻¹²³^-])'
            else:
                r_pat = r'(?<![\d.−+<-])' + re.escape(m['range_low']) + opt_u + sep + re.escape(m['range_high']) + req_u
        q, count = re.subn(r_pat, '', q)
        if count != 1:
            raise ValueError('范围端点或单位与原文不一致。')
    else:
        value = number(m['value'])
        if calc or {'numerator', 'denominator'} & m.keys():
            if m['unit'] != '%' or not all(re.fullmatch('[0-9]+', m.get(k, '')) for k in ('numerator', 'denominator')):
                raise ValueError('比例须给出原文分子和分母。')
            a, b = m['numerator'], m['denominator']
            q, count = re.subn(r'(?<![\d.−+-])' + a + r'\s*/\s*' + b + r'(?!\d|[.,]\d)', '', q)
            if count != 1 or not 0 <= int(a) <= int(b) or not int(b) or not re.fullmatch(r'\d+(?:\.\d+)?', m['value']):
                raise ValueError('核对原文分子/分母及百分比格式。')
            with localcontext() as ctx:
                ctx.prec = 220
                if (Decimal(a)*100/Decimal(b)).quantize(value, rounding=ROUND_HALF_UP) != value:
                    raise ValueError('按给定小数位四舍五入，百分比与分子/分母不一致。保留原报告差异并人工复核。')
        if ('error' in m) != ('error_type' in m) or (calc and ('error' in m or 'statistic' in m)):
            raise ValueError('± 误差须给出 error 和 error_type，不得附在计算比例上。')
        if not calc:
            term = re.escape(m['value'])
            if 'comparator' in m:
                term = COMPARATOR_PATTERNS[m['comparator']] + r'\s*' + term
            if 'error' in m:
                if number(m['error']) < 0:
                    raise ValueError('误差不能为负。')
                term += r'\s*±\s*' + re.escape(m['error'])
                term = rf'(?:{term}|\(\s*{term}\s*\))'
            u_pat = unit_pattern(m['unit'])
            left_b = r'(?<![\d.−+-])' if 'comparator' in m else r'(?<![\d.−+<-])'
            if u_pat is None:
                pattern = left_b + term + rf'(?![a-zA-Z0-9/·⁻¹²³^-])(?!\s*(?:{UNIT_TOKENS}))'
            elif table_mode and header_has_unit(header_cell, m['unit']):
                pattern = left_b + term + rf'(?:\s*{u_pat})?(?![a-zA-Z0-9/·⁻¹²³^-])'
            else:
                pattern = left_b + term + rf'\s*{u_pat}(?![a-zA-Z0-9/·⁻¹²³^-])'
            q, count = re.subn(pattern, '', q)
            if count != 1:
                raise ValueError('原文数值、精度、不等号、± 误差或单位不一致。')

    # Strip DOI strings and non-measurement citation markers (Fig. 2, Table 1, [12], (2025))
    # before checking for stray unbound digits.
    q_residual = CITATION_NUM.sub(' ', DOI.sub(' ', q))
    if re.search(r'\d|±|[<>≤≥]|\b(?:group|control|treated)\b|对照组|实验组', q_residual, re.I):
        raise ValueError('还有未绑定数字、范围、不等号或误差，请缩小到单个数据记录或转人工核对。')


def document(row, pdfs=None):
    if row['url']:
        return row['url']
    path = PurePosixPath(re.sub(r'(?: p\.\d+(?: layout)?)? chars \d+-\d+$', '', row['locator']))
    if path.suffix.lower() == '.md' and path.parent != PurePosixPath('.'):
        companion = str(path.parent) + '.pdf'
        if pdfs is None or companion in pdfs:
            return companion
    return str(path)


def compare(state):
    groups = defaultdict(list)
    references = defaultdict(list)
    measures = defaultdict(list)
    analyte_matrices = defaultdict(lambda: defaultdict(list))
    target_strata = defaultdict(lambda: defaultdict(list))
    analyte_units = defaultdict(lambda: defaultdict(list))
    by_origin = {'reported': 0, 'calculated_percent': 0, 'inferred': 0}
    review_citations = []
    duplicate_reports = []
    primary_docs = set()
    matrix_rows = []
    opposing = {eid for c in state.get('candidates', []) for eid in c.get('contradicts', [])}
    opposing.update(eid for r in state.get('requirements', []) if r.get('status') == 'contradicted' for eid in r.get('evidence', []))
    pdfs = {document(e, set()) for e in state['evidence'] if not e['url']}
    for e in state['evidence']:
        doc = document(e, pdfs)
        groups[doc].append(e['id'])
        role = e.get('study_role')
        if role == 'review_citation':
            review_citations.append(e['id'])
        elif role == 'duplicate_report':
            duplicate_reports.append(e['id'])
        elif role == 'primary_study':
            primary_docs.add(doc)
        for doi in sorted({s.rstrip('.,;:)').lower() for s in DOI.findall(e['quote'] + ' ' + e['url'])}):
            references[doi].append(e['id'])
        if m := e.get('measurement'):
            origin = m.get('origin', 'reported')
            by_origin[origin] = by_origin.get(origin, 0) + 1
            row = dict(evidence_id=e['id'], document=doc, locator=e['locator'], origin=origin,
                       condition=m['condition'], metric=m['metric'], value=m['value'], unit=m['unit'],
                       opposing=e['id'] in opposing)
            for opt in ('subject', 'context', 'setting', 'analyte', 'matrix', 'method', 'concentration',
                        'comparator', 'range_low', 'range_high', 'statistic', 'error', 'error_type', 'n', 'replicate_type'):
                if opt in m:
                    row[opt] = m[opt]
            if role:
                row['study_role'] = role
            matrix_rows.append(row)
            if origin != 'inferred':
                target = m.get('analyte') or m.get('subject') or ''
                stratum = m.get('matrix') or m.get('context') or ''
                key = (m['metric'], target, stratum, m['condition'])
                measures[key].append(e)
                if m.get('analyte') and m.get('matrix'):
                    analyte_matrices[(m['metric'], m['analyte'])][m['matrix']].append(e['id'])
                if target and stratum:
                    target_strata[(m['metric'], target)][stratum].append(e['id'])
                if target:
                    analyte_units[(m['metric'], target, stratum)][m['unit']].append(e['id'])
    conflicts = []
    companion_conflicts = []
    for entries in measures.values():
        if len({tuple(sorted(e['measurement'].items())) for e in entries}) > 1:
            ids = [e['id'] for e in entries]
            conflicts.append(ids)
            docs = {document(e, pdfs) for e in entries}
            exts = {PurePosixPath(re.sub(r'(?: p\.\d+(?: layout)?)? chars \d+-\d+$', '', e['locator'])).suffix.lower()
                    for e in entries if not e['url']}
            if len(docs) == 1 and {'.pdf', '.md'} <= exts:
                companion_conflicts.append(ids)
    non_comparable = [dict(metric=metric, analyte=analyte, by_matrix=dict(mats))
                      for (metric, analyte), mats in analyte_matrices.items() if len(mats) > 1]
    non_comparable_strata = [dict(metric=metric, target=target, by_context=dict(ctx))
                             for (metric, target), ctx in target_strata.items() if len(ctx) > 1]
    unit_mismatches = [dict(metric=metric, analyte=analyte, matrix=mat, by_unit=dict(units))
                       for (metric, analyte, mat), units in analyte_units.items() if len(units) > 1]
    return dict(shared_source_groups=[g for g in groups.values() if len(g) > 1],
                shared_doi_groups=[g for g in references.values() if len(g) > 1],
                possible_disagreements=conflicts,
                companion_disagreements=companion_conflicts,
                non_comparable_matrices=non_comparable,
                non_comparable_strata=non_comparable_strata,
                unit_mismatches=unit_mismatches,
                review_citations=review_citations,
                duplicate_reports=duplicate_reports,
                primary_study_documents=len(primary_docs),
                matrix=matrix_rows[:40],
                bound=by_origin['reported'] + by_origin['calculated_percent'],
                bound_by_origin=by_origin,
                scope='同路径、配套目录或相同 DOI 仅提示可能同源；同名指标和条件的字段差异需回查，不同基质/数据集/实验条件或不同量纲单位不可直接比较，综述转引不计入独立原始研究。')
