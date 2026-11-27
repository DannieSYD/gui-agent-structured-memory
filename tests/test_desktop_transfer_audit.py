import pytest

from examples.desktop_transfer_audit import writer_t4


@pytest.mark.parametrize('paragraphs_changed,tab_inches,expected', [(1, 6, False), (2, 6, True), (2, 5.8, False)])
def test_writer_requires_all_paragraphs_not_only_first(tmp_path, paragraphs_changed, tab_inches, expected):
    docx = pytest.importorskip('docx')
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Inches
    source, saved = tmp_path/'source.docx', tmp_path/'saved.docx'
    document = docx.Document()
    for text in ['one two three four five.', 'six seven eight nine ten.']:
        document.add_paragraph(text)
    document.save(source)
    for p in document.paragraphs[:paragraphs_changed]:
        words = p.text.split()
        p.text = ' '.join(words[:3])+'\t'+' '.join(words[3:])
        p.paragraph_format.tab_stops.add_tab_stop(Inches(tab_inches), WD_TAB_ALIGNMENT.RIGHT)
    document.add_table(rows=5, cols=7)
    document.save(saved)
    checks = writer_t4(saved, source)
    assert checks['original_paragraph_text_preserved']
    assert checks['empty_7_column_5_row_table']
    assert (checks['every_paragraph_split_after_three_words'] and checks['right_tabs_at_text_margin_within_1pt']) is expected
