"""Shared presentation and timestamp helpers."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

JST = timezone(timedelta(hours=9))


def publication_time(value):
    """Compare ISO timestamps as instants, not strings with different offsets."""
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return datetime.min.replace(tzinfo=timezone.utc)


def sort_articles(articles):
    return sorted(articles, key=lambda article: publication_time(article.get("published")), reverse=True)


def jst_date(value):
    instant = publication_time(value)
    if instant.year == 1:
        return ""
    return instant.astimezone(JST).strftime("%Y-%m-%d")


def jst_updated(value):
    instant = publication_time(value)
    if instant.year == 1:
        return ""
    return instant.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def safe_url(value):
    """Only ordinary HTTP(S) URLs may be used in article links and thumbnails."""
    if not isinstance(value, str):
        return ""
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
            return value.strip()
    except ValueError:
        pass
    return ""
