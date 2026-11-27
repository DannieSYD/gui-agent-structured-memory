"""Use the shared private artifact renderer for the completed v2.2 case."""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('v2_private_report', HERE.parent / 'osexpert-calc-t8-structured-memory-analysis-v2-recovery-v1/build_report.py')
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)
report.HERE = HERE
report.RUN = HERE.parent / 'osexpert-calc-t8-structured-memory-v2_2-v1'
report.CASE = report.RUN / 'memory/libreoffice_calc/libreoffice_calc_T8'

if __name__ == '__main__':
    report.main()
