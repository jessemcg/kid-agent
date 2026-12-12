"""Submit limits mirror the trusted TypeScript adapter (JavaScript string units)."""
FRAME_LIMIT = 256 * 1024
SUBMIT_LIMIT = 12_000
PLAN_SUBMIT_LIMIT = 32_768
VISUAL_BODY_LIMIT = 32_000
VISUAL_SOURCE_LIMIT = 16_000


def utf16_units(value):
    return len(value.encode('utf-16-le')) // 2


def check_submit(text, *, plan_message=False):
    limit = PLAN_SUBMIT_LIMIT if plan_message else SUBMIT_LIMIT
    if not isinstance(text, str) or not text or utf16_units(text) > limit:
        raise ValueError(f'The {"assembled plan" if plan_message else "message"} exceeds its text limit ({limit:,} UTF-16 units).')


def visual_text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value and utf16_units(value) <= limit
