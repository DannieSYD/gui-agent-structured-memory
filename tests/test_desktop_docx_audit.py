"""A native footer pass must not hide a blank first-page footer."""
from zipfile import ZipFile

import pytest

from examples.desktop_docx_audit import audit_writer_t2


def document(path, *, first_field=True, body_field=False):
    field = '<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    with ZipFile(path, 'w') as archive:
        archive.writestr('word/document.xml', f'''<w:document
          xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
          <w:body><w:p><w:r><w:t>Heading</w:t></w:r></w:p><w:p>{field if body_field else ''}</w:p>
          <w:sectPr><w:titlePg/><w:footerReference w:type="first" r:id="first"/>
          <w:footerReference w:type="default" r:id="default"/>
          <w:pgSz w:h="16840"/><w:pgMar w:left="1440" w:footer="600"/></w:sectPr>
          </w:body></w:document>''')
        archive.writestr('word/_rels/document.xml.rels', '''<Relationships>
          <Relationship Id="first" Target="footer1.xml"/>
          <Relationship Id="default" Target="footer2.xml"/></Relationships>''')
        for name, content in [('footer1.xml', field if first_field else ''), ('footer2.xml', field)]:
            archive.writestr('word/'+name, '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p>'+content+'</w:p></w:ftr>')


@pytest.mark.parametrize('first_field,body_field,first_number,x,expected', [
    (True, False, '1', 72, True),
    (False, False, '1', 72, False),
    (True, False, '', 72, False),
    (True, False, '1', 250, False),
    (True, True, '1', 72, False),
])
def test_saved_fields_and_actual_render_must_both_satisfy_each_page(
        tmp_path, first_field, body_field, first_number, x, expected):
    fitz = pytest.importorskip('fitz')
    source, saved, pdf = (tmp_path/name for name in ['source.docx', 'saved.docx', 'saved.pdf'])
    document(source)
    document(saved, first_field=first_field, body_field=body_field)
    with fitz.open() as rendered:
        for number in [first_number, '2']:
            page = rendered.new_page(width=595, height=842)
            if number:
                page.insert_text((x, 812), number)
        rendered.save(pdf)
    result = audit_writer_t2(saved, source, pdf)
    assert result['passed'] is expected
