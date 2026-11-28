"""回执与说明的复核。

* 未送出的 draft 换用当前说明，并标出哪一项改变了判断；
* 只是译文措辞变化、办理结果和转介对象不变时，保留原判断；
* 办理人、前置条件或接受窗口发生实质变化时，列明必须重审的回执，
  并说明先前用语为何不能沿用；
* 已送出的 sent 按当时的人和资料回查，不因新说明追溯改写。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .intake import (
    Assessment,
    Briefing,
    STATUS_WAIVED,
    build_briefing,
)
from .materials import Handoff, Materials
from .references import SERVICE_TOPICS, current_sources


@dataclass
class SourceDelta:
    guide_id: str
    kind: str  # verbatim / translation / policy
    detail: str


@dataclass
class AssessmentDelta:
    person_label: str
    service_label: str
    before_state: str
    after_state: str
    before_windows: tuple[str, ...]
    after_windows: tuple[str, ...]
    before_open: tuple[str, ...]
    after_open: tuple[str, ...]
    before_conditions: tuple[str, ...]
    after_conditions: tuple[str, ...]

    @property
    def state_changed(self) -> bool:
        return self.before_state != self.after_state

    @property
    def windows_changed(self) -> bool:
        return self.before_windows != self.after_windows

    @property
    def open_changed(self) -> bool:
        return self.before_open != self.after_open

    @property
    def conditions_changed(self) -> bool:
        return self.before_conditions != self.after_conditions

    @property
    def substantive(self) -> bool:
        return (
            self.state_changed
            or self.windows_changed
            or self.open_changed
            or self.conditions_changed
        )


@dataclass
class HandoffReview:
    handoff: Handoff
    outcome: str  # unchanged / rereview / historical / superseded
    reasons: list[str] = field(default_factory=list)
    deltas: list[AssessmentDelta] = field(default_factory=list)
    source_deltas: list[SourceDelta] = field(default_factory=list)
    current_sources: list[str] = field(default_factory=list)
    prior_sources: list[str] = field(default_factory=list)
    retained: bool = False
    note: str = ""


def _assessment_signature(assessment: Assessment) -> tuple:
    return (
        assessment.person_label,
        assessment.service_label,
        assessment.state,
        tuple(assessment.windows),
        tuple(assessment.open_facts),
        tuple(
            check.key
            for check in assessment.checks
            if check.status not in (STATUS_WAIVED, "提示")
        ),
    )


def _diff(before: Briefing, after: Briefing) -> list[AssessmentDelta]:
    deltas: list[AssessmentDelta] = []
    before_map = {
        (item.person, item.service): item for item in before.assessments
    }
    after_map = {(item.person, item.service): item for item in after.assessments}
    for key in sorted(set(before_map) | set(after_map)):
        old = before_map.get(key)
        new = after_map.get(key)
        if old is None or new is None:
            deltas.append(
                AssessmentDelta(
                    person_label=(new or old).person_label,
                    service_label=(new or old).service_label,
                    before_state=old.state if old else "（原未识别）",
                    after_state=new.state if new else "（现已不涉及）",
                    before_windows=tuple(old.windows) if old else (),
                    after_windows=tuple(new.windows) if new else (),
                    before_open=tuple(old.open_facts) if old else (),
                    after_open=tuple(new.open_facts) if new else (),
                    before_conditions=tuple(
                        check.key for check in old.checks
                    ) if old else (),
                    after_conditions=tuple(
                        check.key for check in new.checks
                    ) if new else (),
                )
            )
            continue
        before_sig = _assessment_signature(old)
        after_sig = _assessment_signature(new)
        if before_sig == after_sig:
            continue
        deltas.append(
            AssessmentDelta(
                person_label=old.person_label,
                service_label=old.service_label,
                before_state=old.state,
                after_state=new.state,
                before_windows=tuple(old.windows),
                after_windows=tuple(new.windows),
                before_open=tuple(old.open_facts),
                after_open=tuple(new.open_facts),
                before_conditions=tuple(
                    check.key for check in old.checks
                ),
                after_conditions=tuple(check.key for check in new.checks),
            )
        )
    return deltas


def _source_delta(materials: Materials, handoff: Handoff) -> list[SourceDelta]:
    deltas: list[SourceDelta] = []
    related_topics = {
        guide.topic for guide in materials.guides.values() if guide.id in handoff.source
    }
    services = {
        service
        for service, topic in SERVICE_TOPICS.items()
        if topic in related_topics
    }
    current = set(current_sources(materials, services))
    for new_id in sorted(current - set(handoff.source)):
        guide = materials.guides[new_id]
        if guide.authority == "central" and guide.language == "zh":
            kind = "policy"
            detail = f"新更正中文本 {new_id}（第 {guide.edition} 版）"
        else:
            kind = "translation"
            detail = f"对应译文 {new_id}"
        deltas.append(SourceDelta(guide_id=new_id, kind=kind, detail=detail))
    for new_id in sorted(set(handoff.source) - current):
        deltas.append(
            SourceDelta(
                guide_id=new_id,
                kind="superseded",
                detail=f"原引用的 {new_id} 已被新版本取代",
            )
        )
    return deltas


def review_handoff(materials: Materials, handoff: Handoff) -> HandoffReview:
    request = materials.requests[handoff.request]
    current = build_briefing(materials, request.id)
    prior = build_briefing(
        materials, request.id, as_of=handoff.time, keep=handoff.source
    )
    deltas = _diff(prior, current)
    source_deltas = _source_delta(materials, handoff)

    substantive = [delta for delta in deltas if delta.substantive]
    only_translation = (
        bool(source_deltas)
        and all(item.kind in ("translation",) for item in source_deltas)
        and not substantive
    )
    policy_added_but_same_result = (
        any(item.kind == "policy" for item in source_deltas)
        and not substantive
        and not only_translation
    )

    review = HandoffReview(
        handoff=handoff,
        outcome="unchanged",
        deltas=deltas,
        source_deltas=source_deltas,
        current_sources=current.sources,
        prior_sources=prior.sources,
        note=handoff.note,
    )

    if handoff.state == "sent":
        review.outcome = "historical"
        review.reasons.append(
            f"已于 {handoff.time} 交付；按当时引用的说明和当时掌握的资料回查，不追溯改写。"
        )
        return review

    if only_translation:
        review.outcome = "unchanged"
        review.retained = True
        review.reasons.append(
            "新增/替换的只是译文，办理结果、前置条件和接受窗口未变，保留原判断。"
        )
        if any(item.kind == "superseded" for item in source_deltas):
            review.reasons.append("原引用的旧编号应换成当前译文编号，判断本身不变。")
        return review

    if policy_added_but_same_result:
        review.outcome = "unchanged"
        review.reasons.append(
            "出现了新的更正说明，但按本留言的人与事核对后，办理结果、前置条件和接受窗口均未改变，可保留原判断。"
        )
        review.reasons.append("回执需改用当前说明编号，以免继续引用旧版。")
        return review

    if substantive:
        review.outcome = "rereview"
        for delta in substantive:
            pieces = []
            if delta.open_changed:
                pieces.append(
                    f"仍待本人确认由 {'、'.join(delta.before_open) or '无'} "
                    f"变为 {'、'.join(delta.after_open) or '无'}"
                )
            if delta.state_changed:
                pieces.append(f"结论由「{delta.before_state}」变为「{delta.after_state}」")
            if delta.windows_changed:
                pieces.append(
                    f"接受窗口由 {'、'.join(delta.before_windows) or '无'} "
                    f"变为 {'、'.join(delta.after_windows) or '无'}"
                )
            if delta.conditions_changed:
                pieces.append(
                    f"适用条件由 {', '.join(delta.before_conditions)} "
                    f"变为 {', '.join(delta.after_conditions)}"
                )
            review.reasons.append(
                f"{delta.person_label}·{delta.service_label}：" + "；".join(pieces)
            )
        review.reasons.append(
            "先前用语按当时掌握的资料写成，未包含上述人、条件或窗口的变化，不能直接沿用。"
        )
        return review

    review.outcome = "unchanged"
    review.retained = True
    review.reasons.append("当前说明与交付时一致，保留原判断。")
    return review


def review_handoffs(materials: Materials) -> list[HandoffReview]:
    return [
        review_handoff(materials, handoff)
        for handoff in sorted(materials.handoffs.values(), key=lambda item: item.time)
    ]


def render_handoffs(reviews: list[HandoffReview]) -> str:
    """把回执复核结果排成清单。"""

    lines: list[str] = []
    headers = {
        "rereview": "需重审",
        "unchanged": "沿用原判断",
        "historical": "已交付，按当时资料回查",
        "superseded": "已被后续回执取代",
    }
    for review in reviews:
        handoff = review.handoff
        lines.append(
            f"{handoff.id}（留言 {handoff.request}，{handoff.time}，{handoff.state}）"
            f"→ {headers.get(review.outcome, review.outcome)}"
        )
        lines.append(f"  原记录：{handoff.note}")
        if review.reasons:
            for reason in review.reasons:
                lines.append(f"  · {reason}")
        changed = [item for item in review.source_deltas if item.kind == "policy"]
        if changed:
            lines.append("  新的更正说明：")
            for item in changed:
                lines.append(f"    - {item.detail}")
        if review.current_sources and set(review.current_sources) != set(handoff.source):
            if review.outcome == "historical":
                lines.append(
                    "  当时引用：" + "、".join(handoff.source)
                    + "（交付后不改写；如另发新回执才适用当前编号）"
                )
            else:
                lines.append("  现应引用：" + "、".join(review.current_sources))
    return "\n".join(lines)
