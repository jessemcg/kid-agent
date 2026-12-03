"""Submit limits mirror the trusted TypeScript adapter (JavaScript string units)."""
SUBMIT_LIMIT = 12_000
PLAN_SUBMIT_LIMIT = 32_768


def utf16_units(value):
    return len(value.encode('utf-16-le')) // 2


def check_submit(text, *, plan_message=False):
    limit = PLAN_SUBMIT_LIMIT if plan_message else SUBMIT_LIMIT
    if not isinstance(text, str) or not text or utf16_units(text) > limit:
        raise ValueError(f'The {"assembled plan" if plan_message else "message"} exceeds its text limit ({limit:,} UTF-16 units).')
