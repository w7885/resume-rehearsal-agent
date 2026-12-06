"""Feedback minimization rules; never send text to a model for redaction."""
from datetime import datetime, timedelta, timezone
import re

RETENTION_DAYS = 30


def cutoff():
    return datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)


def redact(text):
    text = re.sub(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', '[邮箱]', text)
    text = re.sub(r'(?<!\d)\d{17}[\dXx](?!\d)', '[身份证号]', text)
    return re.sub(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)', '[手机号]', text)
