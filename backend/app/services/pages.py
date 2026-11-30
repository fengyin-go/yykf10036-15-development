"""页码区间工具：解析与压缩“1-4,7”这类页码表达式，供调阅凭据与引用校验共用。"""
from __future__ import annotations


def parse_pages(text: object) -> set[int]:
    """把“1-4,7”解析成页码集合；空串返回空集，非法输入抛 ValueError。"""
    pages: set[int] = set()
    normalized = str(text or "").replace("，", ",")
    for part in normalized.split(","):
        part = part.strip()
        if not part:
            continue
        chunk = part.replace("—", "-").replace("–", "-")
        if "-" in chunk:
            start_text, end_text = chunk.split("-", 1)
            start, end = int(start_text.strip()), int(end_text.strip())
            if start > end:
                start, end = end, start
            pages.update(range(start, end + 1))
        else:
            pages.add(int(part))
    return pages


def format_pages(pages: set[int] | list[int]) -> str:
    """把页码集合压缩成“1-4,7”形式，便于展示与存档。"""
    nums = sorted(set(pages))
    if not nums:
        return ""
    ranges: list[tuple[int, int]] = []
    start = prev = nums[0]
    for num in nums[1:]:
        if num == prev + 1:
            prev = num
            continue
        ranges.append((start, prev))
        start = prev = num
    ranges.append((start, prev))
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)
