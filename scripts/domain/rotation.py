"""名单轮转（纯函数）。超限时从 cursor 起选一批，保证长名单不饿死。"""
from __future__ import annotations

from typing import List, Tuple

from shared import constants as C


def select_people(people: List[dict], cursor: int) -> Tuple[List[dict], int]:
    total = len(people)
    if total <= C.MAX_SUBJECTS_PER_RUN:
        return list(people), 0
    start = int(cursor or 0) % total
    chosen: List[dict] = []
    index = start
    while len(chosen) < C.MAX_SUBJECTS_PER_RUN and index < start + total:
        chosen.append(people[index % total])
        index += 1
    return chosen, index % total


def next_cursor(people_count: int, cursor: int, fetched_count: int) -> int:
    if people_count <= C.MAX_SUBJECTS_PER_RUN:
        return 0
    return (int(cursor or 0) + int(fetched_count)) % people_count