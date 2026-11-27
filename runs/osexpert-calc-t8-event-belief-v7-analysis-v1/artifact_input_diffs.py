"""Direct fill differences against the original artifact, after inference only."""
from datetime import date, datetime
from pathlib import Path


def audit_input_fills(run, task):
    import openpyxl
    from examples.osexpert import asset_references
    cache = Path(run) / 'cache/memory' / task['id']
    source = cache / next(a['cache_name'] for a in asset_references(task) if a['role'] == 'input')
    result = cache / task['evaluator']['result']['dest']
    if not source.exists() or not result.exists():
        return {'available': False}
    before, after = openpyxl.load_workbook(source), openpyxl.load_workbook(result)

    def fill(cell):
        return {'pattern': cell.fill.patternType, 'foreground_type': cell.fill.fgColor.type,
                'foreground_value': cell.fill.fgColor.value}

    changes = []
    for sheet in before.sheetnames:
        if sheet not in after:
            continue
        for address in sorted(set(before[sheet]._cells) | set(after[sheet]._cells)):
            a, b = before[sheet].cell(*address), after[sheet].cell(*address)
            if fill(a) == fill(b):
                continue
            changes.append({'sheet': sheet, 'cell': a.coordinate, 'input_fill': fill(a),
                            'output_fill': fill(b), 'input_value': str(a.value), 'output_value': str(b.value),
                            'input_date_weekday': a.value.weekday() if isinstance(a.value, (date, datetime)) else None})
    return {'available': True, 'after_inference_only': True,
            'direct_fill_changes': changes, 'changed_cells': len(changes),
            'method': 'Read original and final workbooks without changing either; separate direct fills from native effective-style grading'}
