"""按窗口说明核对办理条件，并给出可追溯的引用。

原则：

* 中央中文底稿是权威；英文只作为同一 parent 下的译文引用。
* 英文译文没有载明中文底稿里的条件时，不得据此放宽，也不把缺文当成
  “没有要求”；该条件标注为需由具体窗口人工解释。
* 窗口自行补写的说明只覆盖该窗口与它写明的范围，不能与中央底稿拼成
  一份更宽的承诺。
* 更正以 parent 链接；``补充说明`` 只增补其正文所述范围，其余照旧。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .materials import Guide, Materials, Window

SERVICE_WINDOWS = {
    "mobile_payment": ("P",),
    "sim": ("S",),
    "currency": ("C",),
    "unknown": ("I",),
}

# 服务键与说明主题名的对应；两者语义不同，不能互相字符串匹配。
SERVICE_TOPICS = {
    "mobile_payment": "移动支付",
    "sim": "手机卡",
    "currency": "现金兑换",
}

# 条件所需的英文关键词：用于判断对应译文是否真的载明该条件。
# 注意：p1e 的 “verification code” 只讲设备，不等于载明“身份核验须本人完成”。
TRANSLATION_COVERAGE = {
    "verification": (r"\bid\b", r"identit", r"in\s+person"),
    "own_device": (r"device", r"phone", r"verification\s+code"),
    "no_proxy": (r"cannot\s+verif", r"can\s*not\s+verif", r"can't\s+verif",
                 r"not\s+.*verif", r"no\s+one\s+else", r"may\s+not\s+verif"),
    "loaner": (r"loaner", r"temporary"),
    "skip_sim": (r"skip", r"already.*number", r"usable\s+number"),
    "in_person_id": (r"present", r"\bid\b", r"in\s+person"),
    "device_setup": (r"device", r"setup"),
    "companion_inquiry": (r"traveling\s+with", r"companion", r"anyone"),
    "no_sim_inquiry": (r"sim\s+is\s+not\s+needed", r"no\s+sim", r"not\s+need"),
}


@dataclass(frozen=True)
class Condition:
    key: str
    service: str
    summary: str
    required_for: str  # activation / inquiry / both
    blocking: bool
    zh_ids: tuple[str, ...]
    window: str | None = None
    scope_note: str | None = None
    desk_local: bool = False


CONDITIONS: dict[str, Condition] = {
    "verification": Condition(
        key="verification",
        service="mobile_payment",
        summary="办理人须亲自完成身份核验",
        required_for="activation",
        blocking=True,
        zh_ids=("p1",),
    ),
    "own_device": Condition(
        key="own_device",
        service="mobile_payment",
        summary="须有可接收验证码的自用设备",
        required_for="activation",
        blocking=True,
        zh_ids=("p1",),
    ),
    "no_proxy": Condition(
        key="no_proxy",
        service="mobile_payment",
        summary="同伴可代问流程，不能代为核验",
        required_for="activation",
        blocking=True,
        zh_ids=("p1",),
    ),
    "loaner": Condition(
        key="loaner",
        service="mobile_payment",
        summary="已完成核验但只有机场临时借用设备时，先到咨询台预约现场核对，不直接开通",
        required_for="activation",
        blocking=True,
        zh_ids=("p2",),
    ),
    "skip_sim": Condition(
        key="skip_sim",
        service="mobile_payment",
        summary="已有可用号码者可以跳过手机卡办理",
        required_for="both",
        blocking=False,
        zh_ids=("p1",),
    ),
    "in_person_id": Condition(
        key="in_person_id",
        service="sim",
        summary="办理手机卡须本人到场并出示本人证件",
        required_for="activation",
        blocking=True,
        zh_ids=("s1",),
    ),
    "device_setup": Condition(
        key="device_setup",
        service="sim",
        summary="有可使用的设备后，可请手机服务窗口检查设置",
        required_for="activation",
        blocking=False,
        zh_ids=("s1",),
    ),
    "desk_handset": Condition(
        key="desk_handset",
        service="sim",
        summary="仅限本窗口发放的终端，可在 SIM 激活前设置",
        required_for="activation",
        blocking=False,
        zh_ids=("s1",),
        window="S",
        scope_note=(
            "窗口本地英文说明只适用于手机服务窗口自行发放的终端；"
            "不得与中央底稿拼成一份更宽的办理承诺。"
        ),
        desk_local=True,
    ),
    "companion_inquiry": Condition(
        key="companion_inquiry",
        service="currency",
        summary="查询币别时可由同行者代问",
        required_for="inquiry",
        blocking=False,
        zh_ids=("c1",),
    ),
    "no_sim_inquiry": Condition(
        key="no_sim_inquiry",
        service="currency",
        summary="现金兑换查询不需要开通手机服务",
        required_for="inquiry",
        blocking=False,
        zh_ids=("c1",),
    ),
}


# ---------------------------------------------------------------------------
# 版本与译文
# ---------------------------------------------------------------------------


def _chain(materials: Materials, topic: str, language: str) -> list[Guide]:
    guides = [
        guide
        for guide in materials.guides.values()
        if guide.topic == topic
        and guide.authority == "central"
        and guide.language == language
    ]
    return sorted(guides, key=lambda guide: (guide.edition, guide.issue, guide.id))


def effective_chain(materials: Materials, topic: str) -> list[Guide]:
    """返回中文权威链：最高 edition 及其 parent 链上的更正/增补。

    ``补充说明`` 只增加其正文范围，不废除前版；其余更正以正文为准。
    """

    zh = _chain(materials, topic, "zh")
    if not zh:
        return []
    by_id = {guide.id: guide for guide in zh}
    latest = zh[-1]
    chain = [latest]
    cursor = latest
    while cursor.parent and cursor.parent in by_id:
        cursor = by_id[cursor.parent]
        chain.append(cursor)
    return sorted(chain, key=lambda guide: (guide.edition, guide.issue, guide.id))


def translation_for(materials: Materials, zh_guide: Guide) -> Guide | None:
    """同一 parent 下语言为 en 的译文。"""

    candidates = [
        guide
        for guide in materials.guides.values()
        if guide.parent == zh_guide.id and guide.language == "en"
    ]
    return sorted(candidates, key=lambda guide: (guide.edition, guide.issue))[-1] if candidates else None


def _covers(condition_key: str, text: str) -> bool:
    patterns = TRANSLATION_COVERAGE.get(condition_key, ())
    lowered = text.lower()
    return any(re.search(pattern, lowered, re.IGNORECASE) for pattern in patterns)


@dataclass
class Citation:
    condition: Condition
    zh_guide: Guide
    zh_text: str
    en_guide: Guide | None = None
    en_text: str | None = None
    gap: bool = False
    gap_window: str | None = None
    scope_note: str | None = None

    def describe(self) -> str:
        if self.gap:
            window = self.gap_window or "相关窗口"
            return (
                f"中文底稿：{self.zh_text}"
                f"（英文版未载明此条件，须由{window}人工解释，不得按缺文放宽）"
            )
        if self.en_text:
            return f"中文底稿：{self.zh_text} / EN：{self.en_text}"
        return f"中文底稿：{self.zh_text}"


def _guide_text_for(condition: Condition, materials: Materials) -> list[Guide]:
    guides = []
    for guide_id in condition.zh_ids:
        guide = materials.guides.get(guide_id)
        if guide is not None:
            guides.append(guide)
    return guides


def cite(condition: Condition, materials: Materials) -> Citation:
    zh_guides = _guide_text_for(condition, materials)
    if not zh_guides:
        raise KeyError(f"条件 {condition.key} 缺少中文说明")
    zh_guide = zh_guides[-1]
    en_guide = translation_for(materials, zh_guide)
    en_text = en_guide.text if en_guide is not None else None
    gap = False
    gap_window = None
    if condition.desk_local:
        # 窗口自行补写的英文说明不是中央底稿的译文，须由该窗口出面解释。
        gap = True
        gap_window = f"「{materials.windows[condition.window].name}」窗口"
        en_text = None
    elif en_guide is None or not _covers(condition.key, en_guide.text):
        gap = True
        window_id = condition.window or SERVICE_WINDOWS.get(condition.service, ("I",))[0]
        gap_window = f"「{materials.windows[window_id].name}」窗口"
    return Citation(
        condition=condition,
        zh_guide=zh_guide,
        zh_text=zh_guide.text,
        en_guide=en_guide,
        en_text=en_text,
        gap=gap,
        gap_window=gap_window,
        scope_note=condition.scope_note,
    )


def conditions_for(service: str, materials: Materials) -> list[Condition]:
    """只返回在给定资料时点已经发布、因而真正适用的条件。"""

    result = []
    for condition in CONDITIONS.values():
        if condition.service != service:
            continue
        if all(guide_id in materials.guides for guide_id in condition.zh_ids):
            result.append(condition)
    return result


def condition_by_key(key: str, materials: Materials) -> Condition | None:
    condition = CONDITIONS.get(key)
    if condition is None:
        return None
    if not all(guide_id in materials.guides for guide_id in condition.zh_ids):
        return None
    return condition


def current_sources(materials: Materials, services: set[str]) -> list[str]:
    """当前应引用的说明编号：中文权威链 + 有对应译文的英文版。"""

    sources: list[str] = []
    for service in sorted(services):
        topic = SERVICE_TOPICS.get(service)
        if topic is None:
            continue
        for zh_guide in effective_chain(materials, topic):
            sources.append(zh_guide.id)
            en_guide = translation_for(materials, zh_guide)
            if en_guide is not None:
                sources.append(en_guide.id)
    return sources


def uncovered_citations(materials: Materials, services: set[str]) -> list[Citation]:
    result: list[Citation] = []
    for service in sorted(services):
        for condition in conditions_for(service, materials):
            citation = cite(condition, materials)
            if citation.gap:
                result.append(citation)
    return result


def window_for(service: str, materials: Materials) -> list[Window]:
    return [materials.windows[key] for key in SERVICE_WINDOWS.get(service, ("I",))]


def central_topic_titles(materials: Materials) -> dict[str, str]:
    titles: dict[str, str] = {}
    for guide in materials.guides.values():
        if guide.authority == "central" and guide.language == "zh":
            titles[guide.topic] = guide.topic
    return titles
