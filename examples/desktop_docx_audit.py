"""Independent checks of saved Writer T2 files, run only after inference."""
import base64
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile


WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def page_fields(tree):
    instructions, stack = [], []
    for element in tree.iter():
        if element.tag == WORD+'fldSimple':
            instructions.append(element.get(WORD+'instr', ''))
        elif element.tag == WORD+'fldChar':
            kind = element.get(WORD+'fldCharType')
            if kind == 'begin':
                stack.append([])
            elif kind == 'separate' and stack and stack[-1] is not None:
                instructions.append(''.join(stack[-1]))
                stack[-1] = None
            elif kind == 'end' and stack:
                source = stack.pop()
                if source is not None:
                    instructions.append(''.join(source))
        elif element.tag == WORD+'instrText':
            if stack and stack[-1] is not None:
                stack[-1].append(element.text or '')
            elif not stack:
                instructions.append(element.text or '')
    return sum(bool(re.match(r'^\s*PAGE(?:\s|$)', value, re.I)) for value in instructions)


def text(tree):
    return ''.join(element.text or '' for element in tree.iter(WORD+'t'))


def docx_structure(path):
    with ZipFile(path) as archive:
        body = ET.fromstring(archive.read('word/document.xml')).find(WORD+'body')
        title = next(p for p in body.findall(WORD+'p') if text(p).strip())
        section = body.find(WORD+'sectPr')
        sections = list(body.iter(WORD+'sectPr'))
        if section is None or len(sections) != 1:
            raise ValueError('Writer T2 audit expects one document section')
        relationships = ET.fromstring(archive.read('word/_rels/document.xml.rels'))
        targets = {node.get('Id'): node.get('Target') for node in relationships}
        footers = {}
        for ref in section.findall(WORD+'footerReference'):
            target = targets[ref.get(REL+'id')]
            part = target.lstrip('/') if target.startswith('/') else 'word/'+target
            footer = ET.fromstring(archive.read(part))
            footers[ref.get(WORD+'type')] = {'page_fields': page_fields(footer), 'text': text(footer)}
        title_page = section.find(WORD+'titlePg')
        different_first = title_page is not None and title_page.get(WORD+'val', 'true') not in {'0', 'false', 'off'}
        margin = section.find(WORD+'pgMar')
        size = section.find(WORD+'pgSz')
        return {'title': text(title), 'title_page_fields': page_fields(title),
                'body_page_fields': page_fields(body), 'footers': footers,
                'first_footer_kind': 'first' if different_first else 'default',
                'left_margin_pt': int(margin.get(WORD+'left'))/20,
                'footer_margin_pt': int(margin.get(WORD+'footer'))/20,
                'page_height_pt': int(size.get(WORD+'h'))/20}


def audit_writer_t2(docx_path, source_path, pdf_path):
    import fitz
    saved, source = docx_structure(docx_path), docx_structure(source_path)
    pages = []
    with fitz.open(pdf_path) as pdf:
        for index, page in enumerate(pdf):
            kind = saved['first_footer_kind'] if index == 0 else 'default'
            # The saved footer offset locates the baseline independently of body text.
            baseline = page.rect.height-saved['footer_margin_pt']
            matches = [word for word in page.get_text('words')
                       if word[4] == str(index+1) and abs(word[0]-saved['left_margin_pt']) <= 8
                       and word[1] <= baseline+3 and word[3] >= baseline-20]
            pages.append({'page': index+1, 'footer_kind': kind, 'expected_number': str(index+1),
                          'page_field_in_footer': saved['footers'].get(kind, {}).get('page_fields', 0) == 1,
                          'number_rendered_at_bottom_left': bool(matches),
                          'number_boxes': [list(word[:4]) for word in matches]})
    checks = {'exactly_two_rendered_pages': len(pages) == 2,
              'title_preserved': saved['title'] == source['title'],
              'no_title_page_number': saved['title_page_fields'] == 0,
              'no_new_body_page_fields': saved['body_page_fields'] == source['body_page_fields'],
              'both_footer_fields': len(pages) == 2 and all(p['page_field_in_footer'] for p in pages),
              'both_numbers_bottom_left': len(pages) == 2 and all(p['number_rendered_at_bottom_left'] for p in pages)}
    return {'audit_version': 'writer-t2-independent-v1', 'status': 'passed' if all(checks.values()) else 'failed',
            'passed': all(checks.values()), 'checks': checks, 'pages': pages,
            'saved_docx_sha256': hashlib.sha256(Path(docx_path).read_bytes()).hexdigest(),
            'rendered_pdf_sha256': hashlib.sha256(Path(pdf_path).read_bytes()).hexdigest()}


def render_saved_docx(env, docx_path, output_path):
    encoded = base64.b64encode(Path(docx_path).read_bytes()).decode('ascii')
    script = f"""
import base64, json, subprocess, tempfile
from pathlib import Path
work = Path(tempfile.mkdtemp(prefix='writer-independent-audit-'))
source = work/'saved.docx'
source.write_bytes(base64.b64decode({encoded!r}))
subprocess.run(['libreoffice', '-env:UserInstallation='+(work/'profile').as_uri(), '--headless',
                '--convert-to', 'pdf:writer_pdf_Export', '--outdir', str(work), str(source)],
               check=True, timeout=60, stdout=subprocess.DEVNULL)
print(json.dumps({{'pdf_path': str(source.with_suffix('.pdf'))}}))
"""
    reply = env.controller.execute_python_command(script)
    if not reply or reply.get('returncode') != 0:
        raise RuntimeError('Independent saved-document rendering failed')
    guest_path = json.loads(reply['output'].strip())['pdf_path']
    pdf = env.controller.get_file(guest_path)
    if not pdf or not pdf.startswith(b'%PDF-'):
        raise RuntimeError('Independent PDF export is unavailable')
    Path(output_path).write_bytes(pdf)
