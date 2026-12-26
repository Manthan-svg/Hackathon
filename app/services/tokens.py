from functools import lru_cache

import tiktoken

from app.models import Metrics


@lru_cache(maxsize=1)
def encoding():
    return tiktoken.get_encoding("cl100k_base")


def count(text):
    return len(encoding().encode_ordinary(text))


def metrics(total, selected):
    saved = max(0, total - selected)
    return Metrics(original_tokens=total, slice_tokens=selected, tokens_saved=saved,
                   content_reduction_percent=round(100 * saved / total, 2) if total else 0)
