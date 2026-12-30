"""Read-only, conservative glyph checks for scientific notation in PDF text.

Both pypdf text modes can flatten raised digits to e.g. 10-13. Keep the
original observation and offsets. A measurement may use superscripts only
where the corresponding glyphs on that page provide the additional evidence.
"""

from itertools import chain
import re


_UNIT = r'[fpnuµμm]?M(?![\w/·⁻⁺^-])'
_TOKEN = re.compile(rf'(?<![\w.])10[+−-] {{0,3}}[0-9]{{1,3}}(?= {{0,3}}{_UNIT})')
_RAISE = str.maketrans('0123456789-−+', '⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁻⁺')


def _render_ops(page):
    # Isolate pypdf 7.4.2's private API here. Public visitor_text can merge
    # different Tj runs and doesn't expose the position after each glyph run.
    from pypdf._page import _create_fonts, _get_font_resources, _get_page_resources
    from pypdf._text_extraction._layout_mode._fixed_width_page import TextStateManager, recurse_to_target_op
    from pypdf.generic import ContentStream

    fonts = _create_fonts(_get_font_resources(_get_page_resources(page)))
    stream = ContentStream(page.get_contents(), page.pdf, 'bytes')
    ops = chain(stream.operations, [([], b'Q')])
    _, runs = recurse_to_target_op(ops, TextStateManager(), b'Q', fonts, True)
    return runs


def superscripts(page, text, layout, offset, end):
    if not layout or not _TOKEN.search(text, offset, end):
        return []
    try:
        runs = _render_ops(page)
    except Exception:
        # No substitution on unsupported fonts, malformed streams or pypdf changes.
        return []
    marks = []
    # PDF word spacing can be a separate space operator between two touching
    # glyphs. Check positions of the ink on both sides, including the digits.
    ink = [r for r in runs if r.text != ' ']
    for i, base in enumerate(ink[:-2]):
        if not re.search(r'(?<![\w.])10$', base.text):
            continue
        raised = ink[i+1]
        split = bool(re.fullmatch('[+−-]', raised.text))
        if split and i + 3 >= len(ink):
            continue
        digits = ink[i+2] if split else raised
        unit = ink[i+3] if split else ink[i+2]
        exponent = raised.text + (digits.text if split else '')
        if (not re.fullmatch('[+−-][0-9]{1,3}', exponent)
                or not (suffix := re.match(rf' {{0,3}}({_UNIT})', unit.text))):
            continue
        if any(r.rotated or r.flip_vertical or not r.font.interpretable or r.transform[1] or r.transform[2]
               for r in (base, raised, digits, unit)):
            continue
        h = base.font_height
        if not (h > 0 and 0.45*h <= raised.font_height <= 0.85*h and 0.2*h <= raised.ty-base.ty <= 0.65*h
                and abs(unit.ty-base.ty) <= 0.08*h and abs(unit.font_height-h) <= 0.1*h
                and -0.1*h <= raised.tx-base.displaced_tx <= 0.2*h
                and abs(digits.ty-raised.ty) <= 0.05*h and abs(digits.font_height-raised.font_height) <= 0.05*h
                and (not split or -0.05*h <= digits.tx-raised.displaced_tx <= 0.15*h)
                and -0.1*h <= unit.tx-digits.displaced_tx <= 0.65*h):
            continue
        # Count repeated flattened values even if their spacing differs.
        flat = re.compile('10' + re.escape(exponent[0]) + r'\s*' + exponent[1:] + r'(?!\d)')
        if len(flat.findall(text)) != 1 or len(flat.findall(layout)) != 1:
            continue
        match = _TOKEN.match(text, flat.search(text).start())
        other = _TOKEN.match(layout, flat.search(layout).start())
        if not match or not other or match.start() < offset:
            continue
        label = re.compile(r' {0,3}' + re.escape(suffix[1]) + r'(?![\w/·⁻⁺^-])')
        if not label.match(text, match.end(), end) or not label.match(layout, other.end()):
            continue
        marks.append(dict(offset=match.start()-offset, raw=match[0], value='10'+exponent.translate(_RAISE), unit=suffix[1],
                          rise_em=round((raised.ty-base.ty)/h, 3), size_ratio=round(raised.font_height/h, 3)))
    return marks
