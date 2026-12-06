"""记忆：用户的长期偏好、写过的曲子，以及作曲时检索的参考旋律。

三种记忆，对应 Agent 设计里常说的三类：
- 语义记忆（用户偏好）：例如“喜欢小调”“不要大跳”。跨会话保存，规划时带上。
  可以直接写进去，也会从人工审核里学：审核人拒绝时写的理由会存成一条偏好。
- 情景记忆（写过的曲子）：每次渲染后记下标题、调性、拍号。规划时告诉模型最近写过什么，
  让它换着写，不要总是同一个调。
- 参考检索：写旋律前，从 music21 自带的真实民歌里找一两首拍号、调式相同的，移到同一个调，
  取前 4 小节给模型参考风格（借自 Libretto，arXiv 2606.22708：检索同风格的相近曲子当参考）。
  为了防止照抄，评测时会算生成旋律和参考旋律的最长相同音程片段。

前两种存在 LangGraph 的 Store 里（按 ("users", user_id, ...) 分命名空间），节点通过
runtime.store 读写；用 SqliteStore 时存在文件里，进程退出也不丢。
"""

from __future__ import annotations

import random
import time
import uuid
from typing import Optional

from composer import theory
from composer.schemas import Bar, CompositionPlan, Melody, Note

MAX_PREFERENCES = 20
RECENT_PIECES = 3


def _prefs_ns(user_id: str) -> tuple[str, ...]:
    return ("users", user_id, "preferences")


def _pieces_ns(user_id: str) -> tuple[str, ...]:
    return ("users", user_id, "pieces")


# ---------- 语义记忆：偏好 ----------


def remember_preference(store, user_id: str, text: str, source: str = "user") -> None:
    text = text.strip()
    if not text:
        return
    existing = [item.value["text"] for item in store.search(_prefs_ns(user_id), limit=MAX_PREFERENCES)]
    if text in existing:
        return  # 同一条偏好不重复存
    store.put(_prefs_ns(user_id), uuid.uuid4().hex[:8], {"text": text, "source": source, "at": time.time()})


def preferences(store, user_id: str) -> list[str]:
    items = store.search(_prefs_ns(user_id), limit=MAX_PREFERENCES)
    return [item.value["text"] for item in sorted(items, key=lambda i: i.value.get("at", 0))]


def forget_preferences(store, user_id: str) -> int:
    items = store.search(_prefs_ns(user_id), limit=1000)
    for item in items:
        store.delete(_prefs_ns(user_id), item.key)
    return len(items)


# ---------- 情景记忆：写过的曲子 ----------


def record_piece(store, user_id: str, prompt: str, plan: CompositionPlan) -> None:
    store.put(
        _pieces_ns(user_id),
        uuid.uuid4().hex[:8],
        {
            "prompt": prompt,
            "title": plan.title,
            "key": plan.key,
            "time_signature": plan.time_signature,
            "tempo_bpm": plan.tempo_bpm,
            "at": time.time(),
        },
    )


def recent_pieces(store, user_id: str, limit: int = RECENT_PIECES) -> list[dict]:
    items = store.search(_pieces_ns(user_id), limit=100)
    newest = sorted(items, key=lambda i: i.value.get("at", 0), reverse=True)[:limit]
    return [item.value for item in newest]


def memory_block(store, user_id: Optional[str]) -> str:
    """规划节点提示词里的记忆部分。没有记忆时返回空串。"""
    if store is None or not user_id:
        return ""
    lines = []
    prefs = preferences(store, user_id)
    if prefs:
        lines.append("This user's standing preferences (follow them unless the request says otherwise):")
        lines += [f"- {p}" for p in prefs]
    pieces = recent_pieces(store, user_id)
    if pieces:
        lines.append("Pieces this user got recently (vary key and meter when the request leaves them open):")
        lines += [f"- {p['title']}: {p['key']}, {p['time_signature']}, {p['tempo_bpm']} bpm" for p in pieces]
    return "\n".join(lines)


# ---------- 参考检索 ----------


def _transpose(melody: Melody, semitones: int) -> Melody:
    return Melody(
        bars=[
            Bar(
                notes=[
                    Note(
                        pitch=n.pitch if theory.is_rest(n.pitch) else theory.midi_to_name(theory.parse_pitch(n.pitch).midi + semitones),
                        duration=n.duration,
                    )
                    for n in bar.notes
                ]
            )
            for bar in melody.bars
        ]
    )


def find_exemplars(plan: CompositionPlan, k: int = 1, seed: int = 0, tunes=None) -> list[tuple[str, Melody]]:
    """找 k 首拍号、调式相同的民歌，移到计划的调上，返回（标题，前 4 小节）。"""
    from composer import corpus

    tunes = tunes if tunes is not None else corpus.load()
    target = theory.parse_key(plan.key)
    matches = [
        t
        for t in tunes
        if t.time_signature == plan.time_signature and theory.parse_key(t.key).mode == target.mode
    ]
    if not matches:
        return []
    rng = random.Random(f"{plan.key}|{plan.time_signature}|{seed}")
    picked = rng.sample(matches, min(k, len(matches)))
    out = []
    for tune in picked:
        shift = (target.tonic.pitchClass - theory.parse_key(tune.key).tonic.pitchClass) % 12
        if shift > 6:
            shift -= 12  # 就近移调，音域变化最小
        excerpt = Melody(bars=tune.melody.bars[:4])
        out.append((tune.title, _transpose(excerpt, shift)))
    return out


def exemplar_block(exemplars: list[tuple[str, Melody]]) -> str:
    if not exemplars:
        return ""
    lines = [
        "Reference excerpts from real folk tunes in the same meter and mode, transposed to your key. "
        "Use them for idiomatic rhythm and phrasing; do not copy them."
    ]
    for title, melody in exemplars:
        bars = " | ".join(" ".join(f"{n.pitch}/{n.duration:g}" for n in bar.notes) for bar in melody.bars)
        lines.append(f"- {title}: {bars}")
    return "\n".join(lines)


def copy_overlap(melody: Melody, reference: Melody) -> float:
    """生成旋律和参考旋律的最长相同音程片段，占生成旋律音程数的比例（0 到 1）。

    用音程而不是音高比，移调后照抄也能查出来。超过 0.5 说明有一半以上是连续照抄。
    """

    def intervals(m: Melody) -> list[int]:
        midis = [theory.parse_pitch(n.pitch).midi for b in m.bars for n in b.notes if not theory.is_rest(n.pitch)]
        return [b - a for a, b in zip(midis, midis[1:])]

    a, b = intervals(melody), intervals(reference)
    if not a or not b:
        return 0.0
    best = 0
    previous = [0] * (len(b) + 1)
    for x in a:
        current = [0] * (len(b) + 1)
        for j, y in enumerate(b, start=1):
            if x == y:
                current[j] = previous[j - 1] + 1
                best = max(best, current[j])
        previous = current
    return round(best / len(a), 3)


def open_store(path):
    """持久化的 Store：SQLite 文件。返回 (store, 关闭函数)。"""
    import sqlite3

    from langgraph.store.sqlite import SqliteStore

    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    store = SqliteStore(conn)
    store.setup()
    return store, conn.close
