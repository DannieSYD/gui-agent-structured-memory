"""Use the same offline auditor for the independently preserved quota recovery."""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('memory_v2_auditor', HERE.parent / 'osexpert-calc-t8-structured-memory-analysis-v2/analyze.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
audit.HERE = HERE
audit.RUN = HERE.parent / 'osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1'

if __name__ == '__main__':
    audit.main()
