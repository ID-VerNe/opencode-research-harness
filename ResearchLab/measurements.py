"""Small, explicit evidence contracts. Never infer a table layout or study design."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import PurePosixPath
import re


FIELDS = ('condition', 'metric', 'value', 'unit', 'n', 'numerator', 'denominator',
          'error', 'level', 'low', 'high', 'range_low', 'range_high',
          'subject', 'context', 'setting',
          'analyte', 'matrix', 'method', 'concentration', 'control', 'limit_definition')
SCHEMA = dict(type='object', additionalProperties=False,
              description='可选：用于原文单行、连续多行正文（最多4行）或带表头的 Markdown 表格单元格。照录数值字符串、科学计数法和单位。无量纲指标（如 EF、R²、AUC、F1、p 值）unit 填 dimensionless；比例计算标 calculated_percent；模型推断标 inferred。通用分层可用 subject/context/setting，实验化学亦可用 analyte/matrix/concentration。',
              required=['condition', 'metric', 'value', 'unit', 'origin'],
              properties={k: dict(type='string', minLength=1, maxLength=100) for k in FIELDS} | {
                  'table_header': dict(type='string', minLength=1, maxLength=300,
                                       description='同一来源中含竖线的完整表头。quote 只复制整条数据行；condition 照录一个条件单元格，metric 只填指标名，不含括号里的单位，unit 单独填写。'),
                  'origin': dict(enum=['reported', 'calculated_percent', 'inferred'], type='string'),
                  'statistic': dict(enum=['mean', 'median', 'IQR', 'p_value', 'HR', 'OR', 'RR', 'AUC', 'R2', 'r'], type='string'),
                  'error_type': dict(enum=['SD', 'SE', 'unknown'], type='string'),
                  'comparator': dict(enum=['<', '<=', '>', '>=', '~', '≈'], type='string'),
                   'replicate_type': dict(enum=['independent', 'technical', 'biological', 'unspecified'], type='string')})
SCHEMA['properties']['condition']['description'] = '逐字复制实验组或材料名；表格取一个条件单元格。不要包含指标、结果或样本量。'
SCHEMA['properties']['metric']['description'] = '只照录指标名，勿翻译。正文中紧随指标的 mean、median 等统计词只填入 statistic，不并入 metric 或 condition。'
SCHEMA['properties']['statistic']['description'] = '按显式标签填写，如均值填 mean，中位数填 median。保留 quote 中的统计词。'
SCHEMA['properties']['error']['description'] = '± 右侧的误差数值字符串，保留精度，不含 ± 或单位；与 error_type 一起填。'
SCHEMA['properties']['error_type']['description'] = '标准差填 SD，标准误或 SEM 填 SE。只有 ± 且未定义误差类型时填 unknown。'
SCHEMA['properties']['n']['description'] = '仅填写 n= 之后或唯一的样本量列中的正整数字符串，不带 n=。'
SCHEMA['properties']['replicate_type']['description'] = '须有明确重复实验短语或唯一重复类型列。不能从 n、独立性讨论或普通形容词推断。'
SCHEMA['properties']['limit_definition']['description'] = '只照录紧跟 LOD/LOQ 结果的括号判据（如 S/N = 3、3σ/slope）或同一行 Criterion 列，不能用 statistic 代替。'
SCHEMA['properties']['concentration']['description'] = '另行明示的实验浓度，保留完整数值和单位。不能把检测限数值再当作实验浓度。'

SUPERSCRIPTS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+')
MULTIPLY = r'(?:[×✕x*·⋅]|\\times)'
NUM = r'[+−-]?(?:(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d{1,3})?)'
# A space may separate the numerator from the rest of a compound unit.
# This applies both to the quoted span in the source and the value inside it.
TOKEN_END = (r'(?![a-zA-Z0-9/·⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹^-]|[.,]\d|\s+[/·⋅]|'
             r'\s+[a-zA-Zµμ]+(?:⁻|\^?[-−]\d))')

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
    'independent': r'\bindependent (?:replicates?|samples?|experiments?)\b|独立重复|独立样本|独立实验',
    'biological': r'\bbiological replicates?\b|生物学重复',
    'technical': r'\btechnical replicates?\b|技术重复',
}
REPLICATE_COLUMNS = ('replicate type', 'replicate_type', '重复类型', '重复实验类型')
SAMPLE_COLUMNS = ('n', 'sample size', '样本量')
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
LIMIT = re.compile(r'\bLO[DQ]\b|\b(?:detection|quantification) limit\b|\blimit of (?:detection|quantification)\b|检[测出]限|定量限', re.I)
TABLE_LABEL = re.compile(r'(LOD|LOQ|RSD|Recovery)\s*\(([^()]+)\)')
CONCENTRATION = re.compile(rf'({NUM})\s*([fpnuµμmkM]?(?:M|(?:mol|g)/[mµμu]?L)|[%％])')
CRITERION = re.compile(r'(?:(?:S/N|SNR)\s*=\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*σ\s*/\s*slope)', re.I)
CRITERION_COLUMNS = ('criterion', '判据', '检测限判据', '定量限判据')
DOI = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+', re.I)
CITATION_NUM = re.compile(r'(?:\b(?:Fig\.?|Figure|Table|Eq\.?|Ref\.?)\s*\d+[A-Za-z]?\b|\[\d+(?:\s*[-–,]\s*\d+)*\]|\(\s*(?:19|20)\d{2}\s*\))', re.I)


def labels(text):
    return {k for k, pattern in LABELS.items() if re.search(pattern, text, re.I)}


LABEL_ISSUES = {
    'label_in_metric': 'metric 只留指标名，去掉统计或误差标签。',
    'label_in_condition': 'condition 只留组别或材料名，去掉统计或误差标签。',
    'label_in_context': '检查分层字段，去掉其中的统计或误差标签。',
    'missing_statistic': '漏填 statistic。', 'wrong_statistic': 'statistic 与原文不符。',
    'missing_error_type': '漏填 error_type。若原文仅有 ± 而未定义类型，填 unknown。', 'wrong_error_type': 'error_type 与原文不符。',
    'missing_error': '漏填 error，核对 ± 右侧的数值。',
    'unsupported_statistic': '原文未见所填的统计量标签。',
    'unsupported_error_type': '原文未定义误差类型时，± 的 error_type 填 unknown。',
    'ambiguous_statistic': '同一记录中有多个统计量标签，请核对对应关系。',
    'ambiguous_error_type': '同一记录中有多个误差类型标签，请核对对应关系。',
}


class LabelMismatch(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__('measurement：' + ''.join(LABEL_ISSUES[i] for i in issues) +
                         '保留原文 quote；均值或中位数单填 statistic，± 右侧数值填 error，SD 或 SE 填 error_type。'
                         '只修正错填或缺失的字段，不从 ± 猜类型。')


def check_labels(m, explicit, remaining, overlaps):
    expected = {m.get('statistic'), m.get('error_type')} & LABELS.keys()
    if explicit == remaining == expected and ('error' in m) == ('error_type' in m):
        return
    issues = list(dict.fromkeys(overlaps))
    for field, group in [('statistic', {'mean', 'median'}), ('error_type', {'SD', 'SE'})]:
        found = explicit & group
        if found == expected & group:
            continue
        if len(found) > 1:
            reason = 'ambiguous'
        elif not found:
            reason = 'unsupported'
        else:
            reason = 'wrong' if field in m else 'missing'
        issues.append(f'{reason}_{field}')
    if 'error' in m and 'error_type' not in m and not explicit & {'SD', 'SE'}:
        issues.append('missing_error_type')
    if 'error' not in m and ('error_type' in m or explicit & {'SD', 'SE'}):
        issues.append('missing_error')
    raise LabelMismatch(issues)


def quote_pattern(excerpt):
    # Whitespace may be folded, but do not cut off a sign, decimal or exponent.
    left = ''
    if excerpt[0].isdigit() or re.match(r'[+−⁻⁺-][\d⁰¹²³⁴⁵⁶⁷⁸⁹]', excerpt):
        left = (r'(?<![\d+−⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹^-])(?<!\d[.,])(?<!\d[eE])'
                r'(?<!\^ )(?<!\^\{)(?<!\^ \{)(?<!<sup>)(?<!<sup> )(?<![+−-] )(?<!\^\{ )(?<!\^ \{ )')
    if excerpt.startswith('10'):
        # All callers fold whitespace. Do not drop the mantissa from e.g. 1.2 × 10^-8.
        # A letter x in words such as "matrix 10%" is not a multiplication sign.
        left += r'(?<![×✕*·⋅])(?<![×✕*·⋅] )(?<!\\times)(?<!\\times )(?<!\dx)(?<!\dx )(?<!\d x)(?<!\d x )'
    right = (rf'(?!\d|[.,]\d|[+−-] ?\d|[eE][+−-]?\d|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]|\s*\^|<sup>|\s*{MULTIPLY}\s*10)'
             if excerpt[-1].isdigit() else r'(?! ?\d)' if re.search(r'\d[+−-]$', excerpt) else '')
    return re.compile(left + re.escape(excerpt) + right)


def number(s):
    s_norm = ' '.join(s.strip().split())
    # Support paired inline math delimiters. The source matcher still requires
    # the original value and precision, including the copied delimiters.
    s_core = s_norm[1:-1].strip() if len(s_norm) >= 2 and s_norm[0] == '$' and s_norm[-1] == '$' else s_norm
    if s_norm.startswith(r'\(') and s_norm.endswith(r'\)'):
        s_core = s_norm[2:-2].strip()
    if re.fullmatch(NUM, s_core):
        return Decimal(s_core.replace('−', '-'))
    # Match a × 10^b or bare 10^b across ASCII, Unicode superscripts, pypdf plain-text (10-13 / 10−13),
    # LaTeX (\times 10^{-13}), and HTML (10<sup>-13</sup>).
    exp_pat = r'(?:\s*\^\s*(?:\{\s*[+−-]?\s*\d{1,3}\s*\}|[+−-]?\d{1,3})|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}|<sup>\s*[+−-]?\d{1,3}\s*</sup>|[+−-]\d{1,3})'
    m = re.fullmatch(rf'([+−-]?(?:\d+(?:\.\d+)?|\.\d+))\s*{MULTIPLY}\s*10({exp_pat})', s_core)
    if m:
        mantissa = m[1]
    else:
        m = re.fullmatch(rf'([+−-]?)10({exp_pat})', s_core)
        if not m:
            raise ValueError('请照录十进制数字或科学计数法（如 3.20、1.2e-13、1.2 × 10⁻¹³、1.2 × 10-13、10^-15）。')
        if m[2][0] in '+−-':
            raise ValueError('裸写 10-13 等无法区分范围、减法和科学计数法；请用明确上标的来源或填 unbound_reason。')
        mantissa = m[1] + '1'
    exponent = re.sub(r'</?sup>|[\s^{}]', '', m[2]).translate(SUPERSCRIPTS)
    return Decimal((mantissa + 'E' + exponent).replace('−', '-'))


def literal(s):
    return r'(?<![A-Za-z0-9_])' + re.escape(' '.join(s.split())) + r'(?![A-Za-z0-9_])'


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
    if len(r_indices) != 1 or not h_indices or not re.search(r'\.md chars \d+-\d+$', source['locator'], re.I):
        raise ValueError('table_header 仅支持同一 Markdown 来源中唯一的数据行。')
    ri = r_indices[0]
    hi = max((i for i in h_indices if i < ri), default=-1)
    if hi < 0 or ri < hi + 2:
        raise ValueError('table_header 须位于数据行和分隔行上方。')
    h_cells = split_pipe_row(lines[hi])
    for i in range(hi + 1, ri + 1):
        r_cells = split_pipe_row(lines[i])
        divider = all(re.fullmatch(r':?-{3,}:?', c) for c in r_cells)
        if (len(h_cells) < 2 or len(h_cells) != len(r_cells) or divider != (i == hi + 1)
                or '\\|' in lines[i] or '\\|' in header):
            raise ValueError('table_header 与数据行须在同一连续表格，列数一致且只含一个分隔行。')
    metric_cols = [idx for idx, cell in enumerate(h_cells) if re.search(literal(metric), cell)]
    if len(metric_cols) != 1:
        raise ValueError(f'metric "{metric}" 须在 table_header 中唯一匹配一列。')
    col = metric_cols[0]
    return h_cells, r_cells, col


def match_source_span(source, q):
    ends_number = q[-1:].isdigit() or q.endswith((r'\)', '$', '}', '</sup>'))
    tail = rf'(?!\s*(?:±|{UNIT_TOKENS}))' if ends_number else ''
    leading = r'(?<![<>≤≥≈~∼])(?<![<>≤≥≈~∼] )' if re.match(r'[+−\d.$-]|\\\(', q) else ''
    anchor = re.compile(r'(?<![A-Za-z0-9_.+−-])' + leading + re.escape(q) + TOKEN_END + tail)
    if re.search(r'\.pdf p\.\d+ chars ', source['locator'], re.I):
        # The plain extractor can insert a single space between distant columns.
        # Only corroborate against a layout from the very same read, never a later file.
        if not source.get('layout_text') or not _matches_lines(source['layout_text'], anchor, True):
            raise ValueError('普通 PDF 引文无法在同页版面内核对，可能跨栏；请查看 layout 或填 unbound_reason。')
    if _matches_lines(source['content'], anchor, ' layout ' in source['locator']):
        return
    raise ValueError('统计绑定要求原文单行、连续正文（最多4行）或带表头的表格行；跨栏或跨页请拆证据并保留人工核对项。')


def _matches_lines(text, anchor, layout):
    lines = text.splitlines()
    for line in lines:
        if '|' not in line and any(anchor.search(' '.join(cell.split())) for cell in re.split(r' {4,}|\t', line)):
            return True
    # Match contiguous rows only, tracking the same column by its left edge.
    active = []
    for line in lines:
        following = []
        if '|' not in line:
            for match in re.finditer(r'\S(?:[^\t\n]*?\S)?(?= {4,}|\t| *$)', line):
                cell = ' '.join(match[0].split())
                if re.match(r'(?i)^(?:fig(?:ure)?\.?|table|note|footnote)(?:\s|[:：])|^[*†‡]|^[图表]\s*\d|^注[:：]', cell):
                    continue
                start = match.start()
                windows = [(cell, 1)]
                for x, prefix, size in active:
                    if abs(x - start) <= (3 if layout else 0):
                        joined = prefix + ' ' + cell
                        if anchor.search(joined):
                            return True
                        windows.append((joined, size + 1))
                if len(cell.replace(' ', '')) >= 25 and not re.search(r'[。；;.!?]$', cell):
                    following.extend((start, window, n) for window, n in windows if n < 4)
        active = following
    return False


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


def inline_powers(text):
    """Literal Markdown math tokens; no field or condition is inferred."""
    marks = []
    # Never swallow another expression while looking for a trailing unit.
    # Only the explicit multiplication command is valid inside these numbers.
    math = r'(?P<value>\\\((?:[^\\\r\n]|\\times){1,90}\\\)|\$[^$\r\n]{1,90}\$)'
    for hit in re.finditer(r'(?<![\w.])' + math + r' {0,3}(?P<unit>[fpnuµμm]?M)(?![\w/·⁻⁺^-])', text):
        raw = hit['value']
        if '^' not in raw or len(raw) > 94 or '    ' in hit[0] or '\t' in raw:
            continue
        try:
            number(raw)
        except ValueError:
            continue
        marks.append(dict(offset=hit.start(), value=raw, unit=hit['unit']))
        if len(marks) == 3:
            break
    return marks


def _limit_phrases(source):
    """Yield only text immediately tying a labelled limit to one explicit condition."""
    text = source['content']
    label = re.compile(r'\b(?P<metric>(?:limit of (?:detection|quantification)|(?:detection|quantification) limit)'
                       r'(?: \(LO[DQ]\))?|LO[DQ])(?: of| was| is|:| =)?\s+$', re.I)
    # Preserve the whole phrase, without guessing whether it describes a
    # target, a specimen or a method. Reject lists and incomplete clauses.
    condition = re.compile(r'\s+(?:for|in|of)\s+([a-zA-Z][\w@+‐‑-]*(?:\s+[a-zA-Z][\w@+‐‑-]*){0,5})'
                           r'(?=[.;。；](?:\s|$))', re.I)
    for mark in [*source.get('superscripts', []), *source.get('inline_powers', [])]:
        start = mark['offset']
        raw = mark.get('raw', mark['value'])
        if not text.startswith(raw, start):
            continue
        prefix = label.search(text, 0, start)
        unit = re.compile(r' {0,3}' + re.escape(mark['unit'])).match(text, start + len(raw))
        suffix = condition.match(text, unit.end()) if unit else None
        if not prefix or not suffix or len(suffix[1]) > 60:
            continue
        if re.search(r'\b(?:and|or|but|versus|vs|respectively|with|whereas|while|from|to|not|than)\b', suffix[1], re.I):
            continue
        quote = text[prefix.start():suffix.end()]
        if len(quote) <= 240 and not re.search(r'\n\s*\n|\t| {4,}', quote):
            yield quote, dict(condition=' '.join(suffix[1].split()), metric=prefix['metric'],
                              value=mark['value'], unit=mark['unit'])


ASSAY_SAMPLE = (r'(?P<analyte>[a-zA-Z][\w@+-]*) in '
                r'(?P<matrix>(?:\d+(?:\.\d+)?% )?(?:human )?(?:serum|plasma|blood|urine|water|buffer|PBS))'
                rf'(?: at (?P<concentration>{CONCENTRATION.pattern}))?')
ASSAY_METHOD = r'(?P<method>dSERS|SERS|Raman)'
ASSAY_RESULT = (
    r' (?:achieved|showed|had|yielded) (?:an? )?'
    r'(?P<metric>LOD|LOQ|limit of detection|limit of quantification|detection limit) of '
    r'(?P<value>[^();|]{1,60}?)\s*(?P<unit>[fpnuµμm]?M|[fpnuµμm]?g/[mµμu]?L)'
    rf'(?: \((?P<limit_definition>{CRITERION.pattern})\))?'
    r'(?: \(n\s*=\s*(?P<n>\d+)(?:, (?P<replicate_type>independent|technical|biological) replicates)?\))?\.?')
ASSAYS = (re.compile(r'(?:The )?' + ASSAY_METHOD + ' assay for ' + ASSAY_SAMPLE + ASSAY_RESULT),
          re.compile('For ' + ASSAY_SAMPLE + ', ' + ASSAY_METHOD + ASSAY_RESULT))


def assay_fields(text):
    for pattern in ASSAYS:
        if match := pattern.fullmatch(text):
            return {key: value for key, value in match.groupdict().items() if value}


def replicate_label(text, *, column=False):
    if column:
        return next((key for key, pattern in REPLICATE_LABELS.items()
                     if text.casefold() == key or re.fullmatch(pattern, text, re.I)), None)
    # A lone adjective, negation or multiple kinds cannot identify the replicate design.
    if re.search(r'\b(?:not|no|non|without|neither|nor|unknown|unclear|unspecified)\b|非|不|未|无|没有|[?？]', text, re.I):
        return None
    if len(re.findall(r'\b(?:technical|independent|biological)\b|独立|生物学|技术', text, re.I)) != 1:
        return None
    return next((key for key, pattern in REPLICATE_LABELS.items() if re.search(pattern, text, re.I)), None)


def table_conditions(names, cells, metric):
    """Only fields explicitly named by a unique column in this table."""
    fields = {}
    for key, aliases in [('method', ('method', '方法')), ('concentration', ('concentration', '浓度')),
                         ('n', SAMPLE_COLUMNS), ('replicate_type', REPLICATE_COLUMNS), ('limit_definition', CRITERION_COLUMNS)]:
        indices = [i for i, h in enumerate(names) if h in aliases]
        if len(indices) != 1:
            continue
        cell = cells[indices[0]]
        if key == 'replicate_type':
            cell = replicate_label(cell, column=True)
        if key == 'limit_definition' and (not LIMIT.search(metric) or not CRITERION.fullmatch(cell)):
            continue
        if key == 'concentration' and not CONCENTRATION.fullmatch(cell):
            continue
        if recorded_value({key: cell}, key):
            fields[key] = cell
    return fields


def field_hints(source):
    """Suggest literal fields for a few unambiguous formats. Never create evidence."""
    lines = source['content'].splitlines()
    hints = []

    def offer(quote, **fields):
        m = dict(origin='reported', **fields)
        try:
            validate(dict(kind='observed', quote=quote, measurement=m), source)
        except ValueError:
            return
        if len(hints) < 3 and len(quote) <= 240 and len(str(m)) <= 400:
            hints.append(dict(quote=quote, measurement=m))

    for quote, fields in _limit_phrases(source):
        offer(quote, **fields)
        if len(hints) == 3:
            break
    header = None
    for i, line in enumerate(lines):
        if len(hints) == 3:
            break
        line = line.strip()
        if not line or len(line) > 300:
            header = None
            continue
        if '|' in line:
            cells = split_pipe_row(line)
            if i and all(re.fullmatch(':?-{3,}:?', c) for c in cells):
                header = lines[i-1].strip()
                continue
            if not header or len(header) > 300:
                continue
            columns = split_pipe_row(header)
            names = [h.casefold() for h in columns]
            analytes = [i for i, name in enumerate(names) if name in ('analyte', '分析物')]
            matrices = [i for i, name in enumerate(names) if name in ('matrix', '基质')]
            if len(columns) != len(cells) or len(analytes) != 1 or len(matrices) != 1:
                continue
            analyte = cells[analytes[0]]
            for col, cell in zip(columns, cells):
                label = TABLE_LABEL.fullmatch(col)
                if label and re.fullmatch(NUM, cell):
                    fields = table_conditions(names, cells, label[1])
                    offer(line, table_header=header, condition=analyte, analyte=analyte,
                          matrix=cells[matrices[0]], metric=label[1], unit=label[2], value=cell, **fields)
                    break
            continue
        header = None
        if not re.search(r' {4,}|\t', line) and (fields := assay_fields(line)):
            offer(line, condition=fields['analyte'], **fields)
            continue
        # Only explicit group, statistic, error type and sample size; never infer SD from ±.
        stats = re.fullmatch(rf'(Group [\w-]+) ([\w -]+?) (mean|median) ({NUM})\s*±\s*({NUM})\s*'
                             rf'({UNIT_TOKENS})\s*\((SD|SE|SEM)\)\s*n\s*=\s*(\d+)'
                             r'(?:, (independent|technical|biological) replicates)?\.?', line)
        if stats:
            offer(line, condition=stats[1], metric=stats[2], statistic=stats[3], value=stats[4],
                  error=stats[5], unit=stats[6], error_type='SD' if stats[7] == 'SD' else 'SE', n=stats[8],
                  **({'replicate_type': stats[9]} if stats[9] else {}))
            continue
        ef = re.fullmatch(r'([\w@.+/-]+ substrate) (?:exhibited|showed|had) an EF of (.+?) for ([\w-]+) at '
                          rf'({NUM}\s*[fpnuµμm]?M)\.?', line)
        if ef:
            offer(line, condition=ef[1], metric='EF', value=ef[2], unit='dimensionless',
                  analyte=ef[3], concentration=ef[4])
    return hints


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
        headers, row_cells, col = match_table_cell(source, row['quote'], m['table_header'], m['metric'])
        header_cell, target_cell = headers[col], row_cells[col]
        label = TABLE_LABEL.fullmatch(header_cell)
        if label and header_has_unit(header_cell, m['unit']) and m['metric'] != label[1]:
            raise ValueError(f'measurement.metric 只填指标名 {label[1]}，括号内单位单独填入 unit；保留完整 table_header。')
        if m['unit'] == 'dimensionless' and re.search(rf'(?:^|[\s(\[/,])(?:{UNIT_TOKENS})(?=$|[\s)\]])', header_cell):
            raise ValueError('表头已有物理单位或百分号，不可填写 dimensionless。')
        if re.search(rf'[\(\[]\s*(?:{UNIT_TOKENS})\s*[\)\]]', header_cell) and not header_has_unit(header_cell, m['unit']):
            raise ValueError('measurement.unit 与表头单位不一致。')
        q = target_cell
        context_text = ' | '.join(row_cells)
        full_text = header_cell + ' ' + target_cell
    else:
        q = ' '.join(row['quote'].split())
        match_source_span(source, q)
        # The quote remains verbatim. Only use typography captured with this
        # observation, after corroborating the entire quote against the layout.
        for mark in source.get('superscripts', []):
            raw, start = mark['raw'], mark['offset']
            flat = ' '.join(raw.split())
            if flat in q and source['content'].count(raw) == 1 and source['content'].startswith(raw, start):
                q = q.replace(flat, mark['value'])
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
    if not inferred and m['unit'] == 'dimensionless':
        endpoint = re.escape(m.get('range_high', m.get('error', m['value'])))
        if re.search(rf'(?<![\d.]){endpoint}\s*\)?\s*(?:{UNIT_TOKENS})(?![a-zA-Z])', q):
            raise ValueError('原文数值带单位，不可用其他字段遮盖后填 dimensionless。')

    for k in ('condition', 'metric'):
        if re.search(r'±|\bn\s*=|\d\s*/\s*\d|[<>≤≥≈~∼]', m[k], re.I):
            raise ValueError(f'{k} 不应包含误差、样本量、不等号或分数。')

    if 'replicate_type' in m and m['replicate_type'] != 'unspecified':
        if table_mode:
            cols = [i for i, h in enumerate(headers) if h.casefold() in REPLICATE_COLUMNS]
            actual = replicate_label(row_cells[cols[0]], column=True) if len(cols) == 1 and col not in cols else None
        else:
            actual = replicate_label(q)
        if actual != m['replicate_type']:
            raise ValueError(f'replicate_type={m["replicate_type"]} 须在原文中有明确重复类型标注，未写明请填 unspecified。')

    if not table_mode and (assay := assay_fields(q)):
        for key in ('analyte', 'matrix', 'method', 'concentration', 'metric'):
            if key in m and m[key] != assay.get(key):
                raise ValueError(f'{key} 与原文实验条件或指标的位置不符。')

    if 'limit_definition' in m:
        definition = m['limit_definition']
        if origin != 'reported' or not LIMIT.search(m['metric']) or not CRITERION.fullmatch(definition):
            raise ValueError('limit_definition 只支持明确报告的检测限或定量限判据。')
        if table_mode:
            cols = [i for i, h in enumerate(headers) if h.casefold() in CRITERION_COLUMNS]
            if (len(cols) != 1 or col in cols or row_cells[cols[0]] != definition
                    or sum(len(LIMIT.findall(h)) for i, h in enumerate(headers) if i not in cols) != 1
                    or (headers[cols[0]] == '检测限判据' and re.search('LOQ|quantification|定量限', m['metric'], re.I))
                    or (headers[cols[0]] == '定量限判据' and not re.search('LOQ|quantification|定量限', m['metric'], re.I))):
                raise ValueError('limit_definition 须对应唯一的判据列和单一检测限或定量限。')
        else:
            # Consume only the validated parenthesis after this exact result. Leave
            # the entire result for the normal numeric, unit and residual checks.
            suffix = re.escape(' '.join(m['value'].split())) + r'\s*' + re.escape(m['unit'])
            marker = r'\s*\(' + re.escape(' '.join(definition.split())) + r'\)'
            q, count = re.subn('(' + suffix + ')' + marker, r'\1 ', q)
            if count != 1:
                raise ValueError('limit_definition 须逐字复制紧随本条结果的括号内判据。')

    if 'concentration' in m and not CONCENTRATION.fullmatch(m['concentration']):
        raise ValueError('concentration 需单独的完整浓度数值和单位，其他写法请保留原文待查。')
    if not table_mode and 'concentration' in m and LIMIT.search(m['metric']):
        # Validate the two positions before stripping any model-supplied context.
        # Otherwise a swap can leave exactly one plausible number in the sentence.
        cue = r'(?i:\bat\s+|\bconcentration\s*(?:of|was|=|:)\s*|浓度\s*[为是:：=]?\s*)'
        sample = cue + re.escape(' '.join(m['concentration'].split())) + TOKEN_END
        result = (literal(m['metric']) + r'\s*(?i:of|was|is|为|是|=|:|：)?\s*'
                  + (COMPARATOR_PATTERNS[m['comparator']] + r'\s*' if 'comparator' in m else '')
                  + re.escape(' '.join(m['value'].split())) + r'\s*' + re.escape(m['unit']) + TOKEN_END)
        if len(re.findall(sample, q)) != 1 or len(re.findall(result, q)) != 1:
            raise ValueError('concentration 需明确标注实验浓度，检测限或定量限数值须紧跟指标，不能互换。')

    context_fields = ('condition', 'subject', 'context', 'setting', 'analyte', 'matrix', 'method', 'concentration', 'control')
    overlaps = []
    if table_mode:
        # A value in a different column cannot supply a named stratum or sample size.
        aliases = {'analyte': ('analyte', '分析物'), 'matrix': ('matrix', '基质'),
                   'condition': ('condition', '条件'), 'method': ('method', '方法'),
                   'subject': ('subject', '对象'), 'context': ('context', '队列', 'dataset'),
                   'setting': ('setting', '场景'), 'control': ('control', '对照'),
                   'concentration': ('concentration', '浓度')}
        for k in context_fields:
            if k not in m:
                continue
            named = [i for i, h in enumerate(headers) if h.casefold().split(' (')[0] in aliases[k]]
            if k == 'concentration' and (len(named) != 1 or row_cells[named[0]] != m[k]
                    or ('(' in headers[named[0]] and not header_has_unit(headers[named[0]], CONCENTRATION.fullmatch(m[k])[2]))):
                raise ValueError('concentration 须对应完整的浓度列及单位。')
            fields = named
            if k == 'condition' and not named:
                fields = [i for i, h in enumerate(headers) if h.casefold() not in (*SAMPLE_COLUMNS, *REPLICATE_COLUMNS, *CRITERION_COLUMNS)]
            if len(named) > 1 or not any(i != col and row_cells[i] == ' '.join(m[k].split()) for i in fields):
                raise ValueError(f'{k} 必须在本行对应的条件列中出现。')
        explicit = remaining = labels(target_cell) | labels(header_cell)
    else:
        explicit = remaining = labels(q)
        for k in ('condition', 'metric', *context_fields[1:]):
            if k not in m:
                continue
            core = k in ('condition', 'metric')
            if not core and re.search(r'±|\bn\s*=|[<>≤≥≈~∼]', m[k], re.I):
                raise ValueError(f'{k} 不应包含误差或样本量。')
            pattern = literal(m[k])
            # A stratum may repeat the condition; the condition and metric must be distinct.
            if not core and not re.search(pattern, context_text):
                raise ValueError(f'{k} 必须在该条原文中出现。')
            q, count = re.subn(pattern, ' ', q)
            if core and not count:
                raise ValueError(f'{k} 必须在该条原文中出现。')
            if count:
                after = labels(q)
                if remaining != after:
                    overlaps.append('label_in_' + (k if core else 'context'))
                remaining = after

    if inferred:
        # Inferred values still require valid numeric/unit syntax and provenance,
        # without pretending the inferred value literally appeared verbatim.
        number(m['value'])
        unit_pattern(m['unit'])
        return

    stat = m.get('statistic')
    if stat in EXTRA_STAT_LABELS and not re.search(EXTRA_STAT_LABELS[stat], full_text):
        raise ValueError(f'statistic={stat} 须在原文中有显式统计量标注。')
    check_labels(m, explicit, remaining, overlaps)

    if 'n' in m:
        if not re.fullmatch('[1-9][0-9]*', m['n']):
            raise ValueError('样本量 n 须为正整数。')
        q, count = re.subn(r'(?i)\bn\s*=\s*' + m['n'] + r'(?!\d|[.,]\d)', '', q)
        sample_cols = [i for i, h in enumerate(headers) if h.casefold() in SAMPLE_COLUMNS] if table_mode else []
        if sample_cols:
            if count or len(sample_cols) != 1 or col in sample_cols or row_cells[sample_cols[0]] != m['n']:
                raise ValueError('n 须对应唯一的样本量列，不得混用其他标注。')
        elif count != 1:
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
        if not {'range_low', 'range_high'} <= m.keys() or calc or {'error', 'error_type', 'comparator', 'numerator', 'denominator'} & m.keys():
            raise ValueError('范围值须同时给出 range_low 与 range_high，且不能与计算比例、± 误差或不等号混用。')
        r_low, r_high = number(m['range_low']), number(m['range_high'])
        if r_low > r_high:
            raise ValueError('range_low 不能大于 range_high。')
        u_pat = unit_pattern(m['unit'])
        sep = r'\s*(?:-|–|—|~|to|至)\s*'
        if not re.fullmatch(re.escape(m['range_low']) + sep + re.escape(m['range_high']), m['value']):
            raise ValueError('范围的 value 须与 range_low、range_high 数值及精度一致。')
        if u_pat is None:
            r_pat = r'(?<![\d.−+<-])' + re.escape(m['range_low']) + sep + re.escape(m['range_high']) + TOKEN_END + rf'(?!\s*(?:{UNIT_TOKENS}))'
        else:
            opt_u = rf'(?:\s*{u_pat})?'
            req_u = rf'\s*{u_pat}' + TOKEN_END
            if table_mode and header_has_unit(header_cell, m['unit']):
                r_pat = r'(?<![\d.−+<-])' + re.escape(m['range_low']) + opt_u + sep + re.escape(m['range_high']) + opt_u + TOKEN_END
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
        if calc and ('error' in m or 'statistic' in m):
            raise ValueError('± 误差和统计量不得附在计算比例上。')
        if not calc:
            term = re.escape(' '.join(m['value'].split()))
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
                pattern = left_b + term + TOKEN_END + rf'(?!\s*(?:{UNIT_TOKENS}))'
            elif table_mode and header_has_unit(header_cell, m['unit']):
                pattern = left_b + term + rf'(?:\s*{u_pat})?' + TOKEN_END
            else:
                pattern = left_b + term + rf'\s*{u_pat}' + TOKEN_END
            q, count = re.subn(pattern, '', q)
            if count != 1:
                raise ValueError('原文数值、精度、不等号、± 误差或单位不一致。')

    # Strip DOI strings and non-measurement citation markers (Fig. 2, Table 1, [12], (2025))
    # before checking for stray unbound digits.
    q_residual = CITATION_NUM.sub(' ', DOI.sub(' ', q))
    if re.search(r'\\[()]|\$|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]', q_residual):
        raise ValueError('科学计数法须照录完整上标或行内公式，保留定界符并核对单位。')
    if table_mode and re.search(rf'(?<![a-zA-Z])(?:{UNIT_TOKENS})(?![a-zA-Z])', q_residual):
        raise ValueError('单元格中另有单位或百分号，请核对表头和数据行。')
    if re.search(r'\d|±|[<>≤≥≈~∼]|\b(?:group|control|treated)\b|对照组|实验组', q_residual, re.I):
        raise ValueError('还有未绑定数字、范围、不等号或误差，请缩小到单个数据记录或转人工核对。')


def legacy_anchor(locator):
    return ' cite://' in locator and not re.search(r' para\.\d+ cite://\S+$', locator)


def source_path(locator):
    return PurePosixPath(re.sub(r'(?: p\.\d+(?: layout)?)? (?:chars \d+-\d+|(?:para\.\d+ )?cite://\S+)$', '', locator))


def document(row, pdfs=None):
    if row['url']:
        return row['url']
    path = source_path(row['locator'])
    if path.suffix.lower() == '.pdf':
        return str(path.with_suffix('.pdf'))
    if path.suffix.lower() == '.md' and path.parent != PurePosixPath('.'):
        companion = str(path.parent) + '.pdf'
        if pdfs is None or companion in pdfs:
            return companion
    return str(path)


def _measurement_signature(row):
    # Comparison only. Keep signs and significant trailing zeros, never convert
    # units, and never use a normalized number to validate or rewrite a quote.
    fields = row['measurement'].copy()
    fields.pop('table_header', None)
    if 'range_low' not in fields:
        try:
            fields['value'] = number(fields['value']).as_tuple()
        except ValueError:
            pass  # Leave an unrecognized historical spelling distinct.
    return tuple(sorted(fields.items()))


COMPARISON_AXES = {'analyte_or_subject': ('analyte', 'subject'), 'matrix_or_context': ('matrix', 'context'),
                   'method': ('method',)}


def recorded_value(m, key):
    value = m.get(key)
    return value if value and value.casefold() not in ('unspecified', 'unknown', 'n/a', '未说明', '未知', '未报告',
                                                       '未注明', 'not reported', 'not specified', 'nr', '-', '—') else None


def missing_comparison_fields(m):
    """Fields missing from the saved record, not necessarily from the paper."""
    missing = [axis for axis, keys in COMPARISON_AXES.items() if not any(recorded_value(m, k) for k in keys)]
    for key in ('setting', 'control', 'statistic', 'n', 'replicate_type'):
        if not recorded_value(m, key):
            missing.append(key)
    limit = LIMIT.search(m['metric'])
    if (m.get('analyte') or m.get('matrix') or limit) and not recorded_value(m, 'concentration'):
        missing.append('concentration')
    if limit and not recorded_value(m, 'limit_definition'):
        missing.append('limit_definition')
    if m.get('error_type') == 'unknown':
        missing.append('error_type')
    return missing


def opposing_links(state):
    """Keep each use of a counterexample distinct, even when the same E ID is reused."""
    # Read-only projections used by comparison and search may omit the owner ID.
    links = {(eid, 'candidates', c.get('id')) for c in state.get('candidates', []) for eid in c.get('contradicts', [])}
    links.update((eid, 'requirements', r.get('id')) for r in state.get('requirements', [])
                 if r.get('status') == 'contradicted' for eid in r.get('evidence', []))
    return links


def opposing_ids(state):
    return {eid for eid, _, _ in opposing_links(state)}


def condition_differences(rows):
    """Literal contrasts across document groups. Include the linked IDs, never impute missing values."""
    result = {}
    for field in ('analyte', 'subject', 'matrix', 'context', 'method', 'setting', 'concentration', 'control',
                  'statistic', 'limit_definition', 'replicate_type', 'unit'):
        recorded = [(row, value) for row in rows if (value := recorded_value(row, field))]
        if len({row['document'] for row, _ in recorded}) < 2:
            continue
        values = {v if field in ('unit', 'concentration') else v.casefold() for _, v in recorded}
        if len(values) > 1:
            result[field] = [row['evidence_id'] for row, _ in recorded]
    return result


def ranking_contrasts(rows, differences):
    """Only compare numeric conditions within the same explicit unit or criterion family."""
    contrasts = set(differences) - {'unit', 'concentration', 'limit_definition'}
    for field in ('concentration', 'limit_definition'):
        if field not in differences:
            continue
        by_scale = defaultdict(list)
        for row in rows:
            text = recorded_value(row, field) or ''
            if field == 'concentration' and (match := CONCENTRATION.fullmatch(text)):
                by_scale[match[2]].append((row['document'], number(match[1])))
            elif field == 'limit_definition' and (match := CRITERION.fullmatch(text)):
                by_scale['snr' if match[1] else 'sigma'].append((row['document'], number(match[1] or match[2])))
        if any(len({doc for doc, _ in pairs}) > 1 and len({v for _, v in pairs}) > 1 for pairs in by_scale.values()):
            contrasts.add(field)
    return contrasts


def compare(state, *, matrix_limit=40):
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
    opposing = opposing_ids(state)
    primary_opposing = set()
    pdfs = {document(e, set()) for e in state['evidence'] if not e['url']}
    multiple = len({document(e, pdfs) for e in state['evidence'] if not e['url']}) > 1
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
            if not e['url'] and e['id'] in opposing:
                primary_opposing.add(doc)
        for doi in sorted({s.rstrip('.,;:)').lower() for s in DOI.findall(e['quote'] + ' ' + e['url'])}):
            references[doi].append(e['id'])
        if m := e.get('measurement'):
            origin = m.get('origin', 'reported')
            by_origin[origin] = by_origin.get(origin, 0) + 1
            row = dict(evidence_id=e['id'], document=doc, locator=e['locator'], origin=origin,
                        condition=m['condition'], metric=m['metric'], value=m['value'], unit=m['unit'],
                        opposing=e['id'] in opposing)
            if 'observation_id' in e:
                row['observation_id'] = e['observation_id']
            if multiple:
                row['not_recorded'] = missing_comparison_fields(m)
            for opt in ('subject', 'context', 'setting', 'analyte', 'matrix', 'method', 'concentration', 'control', 'limit_definition',
                        'comparator', 'range_low', 'range_high', 'statistic', 'error', 'error_type', 'n', 'replicate_type',
                        'numerator', 'denominator', 'level', 'low', 'high'):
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
    notation = []
    matching_reports = []
    stratify = []
    for entries in measures.values():
        if len(entries) < 2:
            continue
        # Group exact labels only. Missing definitions are not evidence of equivalence.
        fields = ('unit', 'method', 'setting', 'concentration', 'control', 'statistic', 'limit_definition', 'replicate_type',
                  'error_type', 'subject', 'context', 'comparator', 'origin')
        differences = [k for k in fields if len({e['measurement'].get(k) for e in entries}) > 1]
        if differences:
            stratify.append(dict(evidence=[e['id'] for e in entries], fields=differences))
        strata = defaultdict(list)
        same_doc = defaultdict(list)
        reports = defaultdict(list)
        for e in entries:
            strata[tuple(e['measurement'].get(k) for k in fields)].append(e)
            if not e['url']:
                same_doc[document(e, pdfs)].append(e)
                if e['measurement']['origin'] == 'reported':
                    reports[_measurement_signature(e)].append(e)
        # A review and a primary report can quote the same result even in the
        # absence of a DOI. Agreement alone never establishes shared provenance.
        for group in reports.values():
            if len({document(e, pdfs) for e in group}) > 1:
                matching_reports.append([e['id'] for e in group])
        def differs(rows):
            return len({_measurement_signature(e) for e in rows}) > 1
        conflicts.extend([e['id'] for e in group] for group in strata.values() if differs(group))
        for group in same_doc.values():
            exts = {source_path(e['locator']).suffix.lower() for e in group}
            if {'.pdf', '.md'} <= exts:
                if differs(group):
                    companion_conflicts.append([e['id'] for e in group])
                elif len({e['measurement']['value'] for e in group}) > 1:
                    notation.append([e['id'] for e in group])
    non_comparable = [dict(metric=metric, analyte=analyte, by_matrix=dict(mats))
                      for (metric, analyte), mats in analyte_matrices.items() if len(mats) > 1]
    non_comparable_strata = [dict(metric=metric, target=target, by_context=dict(ctx))
                             for (metric, target), ctx in target_strata.items() if len(ctx) > 1]
    unit_mismatches = [dict(metric=metric, analyte=analyte, matrix=mat, by_unit=dict(units))
                       for (metric, analyte, mat), units in analyte_units.items() if len(units) > 1]
    # Compute on every row, before display truncation. A path group is not an
    # independent study and a paired Markdown copy adds no new document here.
    opposed = [[eid for eid in group if eid in opposing] for group in groups.values() if opposing.intersection(group)]
    reported = [row for row in matrix_rows if row['origin'] == 'reported']
    local_ids = {e['id'] for e in state['evidence'] if not e['url'] and
                 e.get('study_role') not in ('review_citation', 'duplicate_report')}
    eligible = {row['evidence_id']: row for row in reported if row['evidence_id'] in local_ids}
    differences = {}
    pending = []
    for req in state.get('requirements', []):
        if req.get('id') and len(eligible) > 1:
            linked = [eligible[eid] for eid in dict.fromkeys(req['evidence']) if eid in eligible]
            if contrast := condition_differences(linked):
                differences[req['id']] = contrast
                if not ranking_contrasts(linked, contrast):
                    pending.append(req['id'])
    recorded = {field: sum(bool(recorded_value(row, field)) for row in reported)
                for field in ('analyte', 'subject', 'matrix', 'context', 'method', 'concentration', 'statistic', 'limit_definition', 'n',
                              'setting', 'control', 'replicate_type', 'error_type')}
    gaps = {axis: [row['evidence_id'] for row in reported if axis in row.get('not_recorded', [])]
            for axis in (*COMPARISON_AXES, 'concentration', 'limit_definition')}
    return dict(shared_source_groups=[g for g in groups.values() if len(g) > 1],
                opposing_records=sum(map(len, opposed)), opposing_documents=len(opposed), opposing_groups=opposed,
                opposing_primary_documents=len(primary_opposing), reported_field_counts=recorded,
                condition_differences=differences, pending_comparisons=pending,
                reported_gaps={k: v for k, v in gaps.items() if v},
                shared_doi_groups=[g for g in references.values() if len(g) > 1],
                matching_reports=matching_reports,
                possible_disagreements=conflicts,
                comparison_gaps=stratify,
                companion_disagreements=companion_conflicts,
                companion_notation_differences=notation,
                non_comparable_matrices=non_comparable,
                non_comparable_strata=non_comparable_strata,
                unit_mismatches=unit_mismatches,
                review_citations=review_citations,
                duplicate_reports=duplicate_reports,
                primary_study_documents=len(primary_docs),
                matrix=matrix_rows[:matrix_limit], matrix_total=len(matrix_rows),
                matrix_truncated=matrix_limit is not None and len(matrix_rows) > matrix_limit,
                bound=by_origin['reported'] + by_origin['calculated_percent'],
                bound_by_origin=by_origin,
                scope='not_recorded 和 reported_gaps 仅指本条未记录或未定义，须确认适用性，不能推断论文未报告。缺项本身不构成反例。condition_differences 只列条件关联文档的字段文字差异，单位须核对换算。opposing_groups 按路径、配套目录或 URL 归组，原研究角色未经核实，文档数不代表独立实验数。')
