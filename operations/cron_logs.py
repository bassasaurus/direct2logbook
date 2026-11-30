"""Bounded, on-demand diagnostics; raw logs are never copied into the database."""
from pathlib import Path
import re
from django.conf import settings
from .maintenance import JOB_BY_NAME


def recent_log(name):
    job = JOB_BY_NAME[name]
    root = Path(settings.APP_TASK_LOG_DIR).resolve()
    path = root / job.log
    if path.is_symlink() or path.resolve().parent != root:
        return 'Log path needs review on the server.'
    try:
        with path.open('rb') as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell()-8192))
            text = stream.read(8192).decode('utf-8', errors='replace')
    except OSError:
        return 'No readable log is available yet.'
    text = re.sub(r'https?://[^\s<>"\']+', '[URL redacted]', text)
    text = re.sub(r'/training/(?:sign|solo|review)/[^\s<>"\']+', '[private link redacted]', text)
    text = re.sub(r'(?im)(authorization\s*[:=]\s*).*', r'\1[redacted]', text)
    text = re.sub(r"(?im)((?:[\w-]*(?:password|secret|token|api[_-]?key|access[_-]?key)[\w-]*[\"']?)\s*[:=]\s*).*", r'\1[redacted]', text)
    text = re.sub(r'\b(?:sntrys_|sntryu_|sk_live_|sk_test_)[A-Za-z0-9_-]+', '[secret redacted]', text)
    text = re.sub(r'[A-Za-z0-9_+/=-]{40,}', '[long value redacted]', text)
    return text
