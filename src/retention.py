"""Calendar retention is opt-in. Legacy checkpoints use individual 48-hour expiry."""
from .errors import StateCorruptionError
from .state import TTL

DAY = 86400
IST_OFFSET = 19800


def expiry(first, days):
    if days is None:
        return first + TTL
    return ((first + IST_OFFSET) // DAY + days) * DAY - IST_OFFSET


def stored_days(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_retention'").fetchone():
        return None
    rows=db.execute("SELECT days FROM calendar_retention LIMIT 2").fetchall()
    if len(rows)!=1 or type(rows[0][0]) is not int or not 1<=rows[0][0]<=30:
        raise StateCorruptionError.issue("Invalid calendar retention policy")
    return rows[0][0]


def deadline_sql(days):
    # Called only with a validated policy. Same integer arithmetic as expiry().
    if days is None:
        return "first_scraped_at+172800"
    if type(days) is not int or not 1<=days<=30:
        raise StateCorruptionError.issue("Invalid calendar retention policy")
    return f"((first_scraped_at+19800)/86400+{days})*86400-19800"
