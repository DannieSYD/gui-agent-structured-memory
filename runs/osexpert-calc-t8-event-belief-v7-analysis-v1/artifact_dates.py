"""Post-inference date representation audit; never exposed during evaluation."""
from datetime import date, datetime, time, timedelta
from pathlib import Path, PurePosixPath
import posixpath
import xml.etree.ElementTree as ET
import zipfile


def raw_values(path):
    main = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rels = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with zipfile.ZipFile(path) as archive:
        targets = {e.attrib['Id']: e.attrib['Target']
                   for e in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
        result = {}
        for sheet in ET.fromstring(archive.read('xl/workbook.xml')).findall(f'.//{{{main}}}sheet'):
            target = targets[sheet.attrib[f'{{{rels}}}id']]
            target = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
            assert '..' not in PurePosixPath(target).parts
            result[sheet.attrib['name']] = {
                cell.attrib['r']: cell.findtext(f'{{{main}}}v')
                for cell in ET.fromstring(archive.read(target)).findall(f'.//{{{main}}}c')}
        return result


def audit_dates(run, task):
    import openpyxl
    from examples.osexpert import asset_references
    cache = Path(run) / 'cache/memory' / task['id']
    input_name = next(a['cache_name'] for a in asset_references(task) if a['role'] == 'input')
    source, result = cache / input_name, cache / task['evaluator']['result']['dest']
    if not source.exists() or not result.exists():
        return {'available': False, 'after_inference_only': True}
    before, after = openpyxl.load_workbook(source), openpyxl.load_workbook(result)
    raw_before, raw_after = raw_values(source), raw_values(result)
    changes = []
    inspected = 0
    for sheet in before:
        if sheet.title not in after:
            continue
        for cell in sheet._cells.values():
            if not isinstance(cell.value, (date, datetime, time, timedelta)):
                continue
            inspected += 1
            current = after[sheet.title][cell.coordinate]
            if cell.value == current.value and cell.number_format == current.number_format:
                continue
            a = raw_before[sheet.title].get(cell.coordinate)
            b = raw_after[sheet.title].get(cell.coordinate)
            changes.append({'sheet': sheet.title, 'cell': cell.coordinate,
                            'input_read_value': str(cell.value), 'output_read_value': str(current.value),
                            'input_read_type': type(cell.value).__name__, 'output_read_type': type(current.value).__name__,
                            'input_number_format': cell.number_format, 'output_number_format': current.number_format,
                            'input_raw_xml_value': a, 'output_raw_xml_value': b,
                            'underlying_serial_unchanged': a is not None and a == b})
    return {'available': True, 'after_inference_only': True,
            'original_date_cells_inspected': inspected, 'date_representation_changes': changes,
            'method': 'Compare original date cells, display formats, decoded values and underlying XLSX XML values separately'}
