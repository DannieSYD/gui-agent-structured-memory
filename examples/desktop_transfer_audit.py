"""Post-rollout checks derived from transfer task instructions and input files."""
from collections import defaultdict
import math


def calc_t3(saved_path, source_path):
    import openpyxl
    source = openpyxl.load_workbook(source_path, data_only=True)
    saved = openpyxl.load_workbook(saved_path, data_only=True)
    try:
        original = list(source['Sheet1'].values)
        totals = defaultdict(float)
        for row in original[1:]:
            totals[str(row[3])] += float(row[6])
        values = list(saved['Sheet2'].values) if 'Sheet2' in saved else []
        headers = next((i for i, row in enumerate(values) if set(totals) <= set(row)), None)
        correct_totals = False
        if headers is not None and headers+1 < len(values):
            indexes = {name: values[headers].index(name) for name in totals}
            correct_totals = all(isinstance(values[headers+1][i], (int, float)) and
                                 math.isclose(values[headers+1][i], totals[name], abs_tol=.001)
                                 for name, i in indexes.items())
        metadata = openpyxl.load_workbook(saved_path)
        try:
            pivot_present = 'Sheet2' in metadata and bool(metadata['Sheet2']._pivots)
        finally:
            metadata.close()
        return {'sheet_order': saved.sheetnames == ['Sheet1', 'Sheet3', 'Sheet2'],
                'source_sheet_preserved': 'Sheet1' in saved and list(saved['Sheet1'].values) == original,
                'copied_sheet_values': 'Sheet3' in saved and list(saved['Sheet3'].values) == original,
                'pivot_feature_used': pivot_present, 'promotion_headers_and_totals': correct_totals}
    finally:
        saved.close()
        source.close()


def impress_t3(saved_path, source_path):
    from pptx import Presentation
    source, saved = Presentation(source_path), Presentation(saved_path)
    candidates = [s for s in source.slides[0].shapes if s.has_text_frame and s.text.strip()]
    title = max(candidates, key=lambda s: max((r.font.size or 0 for p in s.text_frame.paragraphs for r in p.runs), default=0))
    titles = [s for s in saved.slides[0].shapes if s.has_text_frame and s.text.strip() == title.text.strip()]
    runs = [(p, r) for s in saved.slides[0].shapes if s.has_text_frame
            for p in s.text_frame.paragraphs for r in p.runs if r.text.strip()]
    bold = [r.font.bold if r.font.bold is not None else p.font.bold for p, r in runs]
    title_runs = [(p, r) for s in titles for p in s.text_frame.paragraphs for r in p.runs if r.text.strip()]
    sizes = [r.font.size if r.font.size is not None else p.font.size for p, r in title_runs]
    underline = [r.font.underline if r.font.underline is not None else p.font.underline for p, r in title_runs]
    rows = [[c.text for c in s.table.rows[0].cells] for s in saved.slides[3].shapes if s.has_table]
    return {'slide4_table_header': ['T1', 'T2', 'T3', 'T4'] in rows,
            'slide1_all_text_bold': all(bold) if bold and all(v is not None for v in bold) else None,
            'title_44pt': all(math.isclose(v.pt, 44) for v in sizes) if sizes and all(v is not None for v in sizes) else None,
            'title_underlined': all(bool(v) for v in underline) if underline and all(v is not None for v in underline) else None}


def writer_t4(saved_path, source_path):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    source, saved = Document(source_path), Document(saved_path)
    original = [p.text.split() for p in source.paragraphs if p.text.strip()]
    paragraphs = [p for p in saved.paragraphs if p.text.strip()]
    preserved = [p.text.split() for p in paragraphs] == original
    splits, aligned, at_margin = [], [], []
    section = saved.sections[0]
    text_width = section.page_width-section.left_margin-section.right_margin
    for index, paragraph in enumerate(paragraphs):
        parts = paragraph.text.split('\t')
        expected = original[index] if index < len(original) else []
        splits.append(len(parts) == 2 and parts[0].split() == expected[:3] and parts[1].split() == expected[3:])
        styles, style = [], paragraph.style
        while style is not None:
            styles.append(style.paragraph_format)
            style = style.base_style
        formats = [paragraph.paragraph_format, *styles]
        alignment = next((f.alignment for f in formats if f.alignment is not None), WD_ALIGN_PARAGRAPH.LEFT)
        tabs = {}
        for fmt in reversed(formats):
            for stop in fmt.tab_stops:
                if stop.alignment == WD_TAB_ALIGNMENT.CLEAR:
                    tabs.pop(stop.position, None)
                else:
                    tabs[stop.position] = stop.alignment
        aligned.append(alignment == WD_ALIGN_PARAGRAPH.LEFT and WD_TAB_ALIGNMENT.RIGHT in tabs.values())
        right_positions = [position for position, alignment in tabs.items() if alignment == WD_TAB_ALIGNMENT.RIGHT]
        right_indent = next((f.right_indent for f in formats if f.right_indent is not None), 0)
        offsets = [abs(text_width-right_indent-position)/12700 for position in right_positions]
        at_margin.append(any(offset <= 1 for offset in offsets))
    table = saved.tables[-1] if saved.tables else None
    shape = len(saved.tables) == len(source.tables)+1 and table is not None and len(table.rows) == 5 and len(table.columns) == 7
    blank = table is not None and all(not cell.text.strip() for row in table.rows for cell in row.cells)
    return {'original_paragraph_text_preserved': preserved,
            'every_paragraph_split_after_three_words': preserved and all(splits),
            'right_tab_alignment_each_paragraph': bool(paragraphs) and all(aligned),
            'right_tabs_at_text_margin_within_1pt': bool(paragraphs) and all(at_margin),
            'empty_7_column_5_row_table': shape and blank,
            'table_after_text': table is not None and not any(''.join(node.itertext()).strip()
                for node in table._element.itersiblings() if node.tag.endswith('}p'))}


def audit_transfer_task(name, saved_path, source_path):
    checks = {'libreoffice_calc/libreoffice_calc_T3': calc_t3,
              'libreoffice_impress/libreoffice_impress_T3': impress_t3,
              'libreoffice_writer/libreoffice_writer_T4': writer_t4}[name](saved_path, source_path)
    state = 'failed' if any(value is False for value in checks.values()) else 'inconclusive' if any(
        value is None for value in checks.values()) else 'passed'
    return {'audit_version': 'transfer-instruction-audit-v1', 'status': state,
            'passed': True if state == 'passed' else False if state == 'failed' else None,
            'checks': checks, 'coverage': 'listed user requirements; not a complete preservation proof'}
