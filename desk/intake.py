"""把留言、说明和窗口信息合成值班视图。

每个“人 × 服务”单独判断，前置条件只认该人自己的留言事实：

* 同行者说“他已经核验过”只是转述，标为待本人确认，不能当成已核验；
* 同行者的自用设备不能算到办理人名下；
* 一项服务被挡住时，其他窗口可办的部分照常列出；
* 仍在等资格信息的后续服务，单独说明该缺口是否同样挡住后续办理。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .materials import Materials, Request
from .references import (
    Citation,
    Condition,
    cite,
    conditions_for,
    current_sources,
    uncovered_citations,
    window_for,
)
from .text import (
    SERVICE_LABELS,
    Fact,
    Need,
    ParsedRequest,
    analyze_request,
    minimal_fragment,
)

STATUS_CONFIRMED = "已从留言确认"
STATUS_REPORTED = "同行者转述，待本人确认"
STATUS_MISSING = "留言未说明，待本人确认"
STATUS_BLOCKED = "明确不符，须先处理"
STATUS_WAIVED = "不适用"
STATUS_SATISFIED = "已满足，无需办卡"
STATUS_ALTERNATE = "不满足自用设备，按更正改道"
STATUS_NOTE = "提示"

STATE_PROCEED = "可继续办理"
STATE_CONFIRM = "可受理，待本人补一项确认"
STATE_REROUTE = "改由咨询台预约核对，不直接开通"
STATE_BLOCKED = "本人条件未满足，暂不能办理"
STATE_NOT_NEEDED = "本人明确不办"
STATE_CLARIFY = "需先澄清要办的服务"

STATE_ORDER = {
    STATE_PROCEED: 0,
    STATE_CONFIRM: 1,
    STATE_REROUTE: 2,
    STATE_BLOCKED: 3,
    STATE_CLARIFY: 4,
    STATE_NOT_NEEDED: 5,
}


@dataclass
class Check:
    key: str
    summary: str
    status: str
    evidence: str | None
    citation: Citation
    relayed: bool = False
    next_step: str | None = None


@dataclass
class Assessment:
    person: str
    person_label: str
    service: str
    service_label: str
    polarity: str
    inquiry: bool
    relayed: bool
    windows: list[str]
    state: str
    checks: list[Check] = field(default_factory=list)
    open_facts: list[str] = field(default_factory=list)
    next_step: str = ""
    order_note: str | None = None
    fragments: list[str] = field(default_factory=list)
    currency: str | None = None
    replaces: str | None = None
    depends_on: str | None = None
    handoff: dict[str, dict[str, str]] = field(default_factory=dict)
    receipt: list[Citation] = field(default_factory=list)
    local_notes: list[str] = field(default_factory=list)

    @property
    def sort_key(self) -> tuple[int, str, str]:
        return (0 if self.polarity == "want" else 1, self.person, self.service)


@dataclass
class Briefing:
    request: Request
    parsed: ParsedRequest
    assessments: list[Assessment]
    sources: list[str]
    gaps: list[Citation]
    ordering: list[tuple[str, str, str]]
    private_omitted: int
    people: dict[str, str]
    window_names: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 资料时点
# ---------------------------------------------------------------------------


def materials_at(
    materials: Materials, as_of: str | None, keep: tuple[str, ...] = ()
) -> Materials:
    """按可用时点截取说明；sent 回执用交付时点回查当时口径。

    回执当时实际引用过的说明即使后来被取代，也保留在“当时”的视图里，
    以便回查；``keep`` 只影响回查，不影响当前口径。
    """

    if as_of is None:
        return materials
    guides = {
        key: guide
        for key, guide in materials.guides.items()
        if guide.issue <= as_of or key in keep
    }
    return Materials(
        windows=materials.windows,
        guides=guides,
        requests=materials.requests,
        handoffs=materials.handoffs,
    )


# ---------------------------------------------------------------------------
# 事实辅助
# ---------------------------------------------------------------------------


def _fact(facts: dict[str, Fact], name: str) -> Fact | None:
    return facts.get(name)


def _fact_status(fact: Fact | None, own_statement: bool, positive: bool = True) -> str:
    if fact is None:
        return STATUS_MISSING
    if not own_statement:
        return STATUS_REPORTED
    return STATUS_CONFIRMED if positive else STATUS_BLOCKED


def _short_fact(fact: Fact | None) -> str | None:
    if fact is None:
        return None
    labels = {
        ("verification", "done"): "已完成本人核验",
        ("verification", "not_done"): "未做过本人核验",
        ("device", "own"): "自用设备",
        ("device", "loaner"): "机场临时借用设备",
        ("device", "none"): "未带设备",
        ("number", "own"): "已有可用号码",
        ("presence", "yes"): "已说明本人到场",
        ("id_document", "yes"): "本人证件",
    }
    label = labels.get((fact.name, fact.value), fact.value)
    return f"{label}（原句：{fact.quote}）"


# ---------------------------------------------------------------------------
# 单个服务的判断
# ---------------------------------------------------------------------------


def assess_need(
    need: Need,
    parsed: ParsedRequest,
    materials: Materials,
) -> Assessment:
    windows = [window.id for window in window_for(need.service, materials)]
    assessment = Assessment(
        person=need.applicant,
        person_label=need.applicant_label,
        service=need.service,
        service_label=SERVICE_LABELS.get(need.service, need.service),
        polarity=need.polarity,
        inquiry=need.inquiry,
        relayed=need.relayed,
        windows=windows,
        state=STATE_PROCEED,
        fragments=[minimal_fragment(fragment, need.service) for fragment in need.fragments],
        currency=need.currency,
        replaces=need.replaces,
        depends_on=need.depends_on,
    )

    if need.polarity == "decline":
        assessment.state = STATE_NOT_NEEDED
        assessment.next_step = "按本人意思不转该窗口"
        if need.replaces:
            assessment.next_step += f"；已改问{SERVICE_LABELS.get(need.replaces, need.replaces)}"
        return assessment

    if need.service == "unknown":
        assessment.state = STATE_CLARIFY
        assessment.next_step = "由咨询服务先澄清本人要办的服务"
        assessment.open_facts = ["要办的服务"]
        assessment.windows = ["I"]
        return assessment

    facts = parsed.facts.get(need.applicant, {})
    own_statement = need.applicant == "self" or not need.relayed

    if need.service == "mobile_payment":
        _assess_payment(assessment, facts, own_statement, materials)
    elif need.service == "sim":
        _assess_sim(assessment, facts, own_statement, materials)
    elif need.service == "currency":
        _assess_currency(assessment, facts, own_statement, materials)

    _finalise_state(assessment)
    assessment.handoff = _handoff_fields(assessment, facts)
    assessment.receipt = _receipt_conditions(assessment)
    return assessment


def _check(
    condition: Condition, status: str, evidence: str | None, materials: Materials,
    relayed: bool = False, next_step: str | None = None,
) -> Check:
    return Check(
        key=condition.key,
        summary=condition.summary,
        status=status,
        evidence=evidence,
        citation=cite(condition, materials),
        relayed=relayed,
        next_step=next_step,
    )


def _assess_payment(
    assessment: Assessment,
    facts: dict[str, Fact],
    own_statement: bool,
    materials: Materials,
) -> None:
    verification = _fact(facts, "verification")
    device = _fact(facts, "device")
    number = _fact(facts, "number")
    conditions = {condition.key: condition for condition in conditions_for("mobile_payment", materials)}

    primary_window = "P"

    # 身份核验只看办理人本人。同行者转述的“已核验”只标待本人确认。
    if verification is None:
        verification_status = STATUS_MISSING
        assessment.open_facts.append("身份核验（本人）")
    elif verification.value == "not_done":
        verification_status = STATUS_BLOCKED
    else:
        verification_status = STATUS_CONFIRMED if own_statement else STATUS_REPORTED
        if not own_statement:
            assessment.open_facts.append("身份核验（本人确认）")
    assessment.checks.append(
        _check(
            conditions["verification"],
            verification_status,
            _short_fact(verification),
            materials,
            relayed=not own_statement,
            next_step=(
                "核验须本人完成，同伴不能代核验"
                if verification_status == STATUS_BLOCKED
                else None
            ),
        )
    )

    # 设备使用权只算办理人名下的设备；同行者的自用手机不并入。
    if device is None:
        device_status = STATUS_MISSING
        assessment.open_facts.append("设备使用权（本人）")
    elif device.value in ("loaner", "none"):
        device_status = STATUS_BLOCKED
    else:
        device_status = STATUS_CONFIRMED if own_statement else STATUS_REPORTED
        if not own_statement:
            assessment.open_facts.append("设备使用权（本人确认）")

    # 更正版 p2：已核验但只有临时借用设备 → 咨询台预约现场核对，不直接开通。
    # 更正未发布前（如早于 13:00 的旧回执），不得用后来的说明回填判断。
    has_loaner = device is not None and device.value == "loaner"
    loaner_condition = conditions.get("loaner")
    if has_loaner and loaner_condition is not None:
        verification_ready = verification is not None and verification.value == "done"
        device_check = _check(
            conditions["own_device"],
            STATUS_ALTERNATE if verification_ready else STATUS_BLOCKED,
            _short_fact(device),
            materials,
            relayed=not own_statement,
            next_step="按更正说明改由咨询服务预约现场核对",
        )
        assessment.checks.append(device_check)
        assessment.checks.append(
            _check(
                loaner_condition,
                STATUS_CONFIRMED if verification_ready else STATUS_MISSING,
                _short_fact(device),
                materials,
                relayed=not own_statement,
                next_step=(
                    "先到咨询台预约现场核对，不直接转开通"
                    if verification_ready
                    else "先完成本人核验，才谈预约核对"
                ),
            )
        )
        if verification_ready:
            assessment.state = STATE_REROUTE
            assessment.windows = ["I"]
            assessment.next_step = "转咨询服务预约现场核对；支付窗口不直接开通"
            if not own_statement:
                assessment.next_step += "；核验记录由同行者转述，现场仍须本人确认"
        else:
            assessment.state = STATE_BLOCKED
            assessment.next_step = "本人须先完成身份核验；有自用设备后再按常规办理"
        assessment.checks.append(
            _check(
                conditions["no_proxy"],
                STATUS_NOTE,
                "本条由同行者代问" if not own_statement else "本人自述",
                materials,
                relayed=not own_statement,
                next_step=(
                    "窗口只向本人核验；同行者仅可代问流程"
                    if not own_statement
                    else None
                ),
            )
        )
        return

    assessment.checks.append(
        _check(
            conditions["own_device"],
            device_status,
            _short_fact(device),
            materials,
            relayed=not own_statement,
        )
    )

    # 同伴可代问，不能代核验：办理人不等于说话人时必须写明。
    assessment.checks.append(
        _check(
            conditions["no_proxy"],
            STATUS_NOTE,
            "本条由同行者代问" if not own_statement else "本人自述",
            materials,
            relayed=not own_statement,
            next_step=(
                "窗口只向本人核验；同行者仅可代问流程"
                if not own_statement
                else None
            ),
        )
    )

    if number is not None and number.value == "own":
        assessment.checks.append(
            _check(
                conditions["skip_sim"],
                STATUS_SATISFIED,
                _short_fact(number),
                materials,
            )
        )

    if device_status == STATUS_BLOCKED:
        assessment.state = STATE_BLOCKED
        assessment.next_step = "本人需有可接收验证码的自用设备"
    elif verification_status == STATUS_BLOCKED:
        assessment.state = STATE_BLOCKED
        assessment.next_step = "本人须先完成身份核验；同伴不能代核验"
    elif assessment.open_facts:
        assessment.state = STATE_CONFIRM
        assessment.next_step = "支付窗口受理时由本人补确认：" + "、".join(
            dict.fromkeys(assessment.open_facts)
        )
    else:
        assessment.state = STATE_PROCEED
        assessment.next_step = "由支付窗口按本人核验与自用设备办理"


def _assess_sim(
    assessment: Assessment,
    facts: dict[str, Fact],
    own_statement: bool,
    materials: Materials,
) -> None:
    presence = _fact(facts, "presence")
    document = _fact(facts, "id_document")
    device = _fact(facts, "device")
    conditions = {condition.key: condition for condition in conditions_for("sim", materials)}

    if presence is None and document is None:
        status = STATUS_MISSING
        evidence = None
        assessment.open_facts.extend(["本人到场", "本人证件"])
    elif presence is not None and document is not None:
        status = STATUS_CONFIRMED if own_statement else STATUS_REPORTED
        evidence = "、".join(filter(None, [_short_fact(presence), _short_fact(document)]))
        if not own_statement:
            assessment.open_facts.extend(["本人到场确认", "本人证件"])
    else:
        status = STATUS_MISSING
        evidence = _short_fact(presence or document)
        assessment.open_facts.append("本人到场与本人证件")
    assessment.checks.append(
        _check(
            conditions["in_person_id"],
            status,
            evidence,
            materials,
            relayed=not own_statement,
            next_step="办卡须本人到场并出示本人证件",
        )
    )
    assessment.checks.append(
        _check(
            conditions["device_setup"],
            STATUS_NOTE,
            _short_fact(device),
            materials,
        )
    )
    assessment.state = STATE_PROCEED if status == STATUS_CONFIRMED else STATE_CONFIRM
    assessment.next_step = (
        "手机服务窗口按本人证件办卡"
        if status == STATUS_CONFIRMED
        else "手机服务窗口受理时由本人补确认到场与证件"
    )

    # 窗口本地说明只覆盖该窗口自行发放的终端，并须由窗口人工解释。
    local_condition = conditions.get("desk_handset")
    if local_condition is not None:
        local = cite(local_condition, materials)
        if local.gap:
            assessment.local_notes.append(
                f"「{materials.windows['S'].name}」窗口的英文说明只适用于该窗口发放的终端，"
                f"须由该窗口人工解释；不能与中央底稿合并成更宽承诺。"
            )


def _assess_currency(
    assessment: Assessment,
    facts: dict[str, Fact],
    own_statement: bool,
    materials: Materials,
) -> None:
    conditions = {condition.key: condition for condition in conditions_for("currency", materials)}
    currency = assessment.currency or (
        _fact(facts, "currency").value if _fact(facts, "currency") else None
    )
    assessment.currency = currency

    if currency is None:
        assessment.open_facts.append("币别")
        assessment.checks.append(
            _check(
                conditions["companion_inquiry"],
                STATUS_MISSING,
                None,
                materials,
                relayed=not own_statement,
            )
        )
        assessment.state = STATE_CONFIRM
        assessment.next_step = "现金兑换窗口受理时确认币别"
    else:
        assessment.checks.append(
            _check(
                conditions["companion_inquiry"],
                STATUS_CONFIRMED,
                f"币别 {currency}",
                materials,
                relayed=not own_statement,
                next_step=(
                    "同行者可代问币别；实际兑换仍按本人办理"
                    if not own_statement
                    else None
                ),
            )
        )
        assessment.state = STATE_PROCEED
        assessment.next_step = f"现金兑换窗口查询 {currency}"

    assessment.checks.append(
        _check(
            conditions["no_sim_inquiry"],
            STATUS_WAIVED,
            "查询不需要手机服务",
            materials,
        )
    )
    if not own_statement:
        assessment.open_facts.append("实际兑换人")


def _finalise_state(assessment: Assessment) -> None:
    if assessment.state in (STATE_REROUTE, STATE_CLARIFY, STATE_NOT_NEEDED, STATE_BLOCKED):
        return
    blocking = [
        check
        for check in assessment.checks
        if check.status == STATUS_BLOCKED and check.key != "no_proxy"
    ]
    missing = [
        check
        for check in assessment.checks
        if check.status in (STATUS_MISSING, STATUS_REPORTED)
    ]
    if blocking and assessment.service != "mobile_payment":
        assessment.state = STATE_BLOCKED
    elif any(check.status in (STATUS_MISSING, STATUS_REPORTED) for check in missing):
        if assessment.state != STATE_BLOCKED:
            assessment.state = STATE_CONFIRM
    else:
        assessment.state = STATE_PROCEED


def _handoff_fields(assessment: Assessment, facts: dict[str, Fact]) -> dict[str, dict[str, str]]:
    """按窗口 info 类型留最小片段，不带无关私事。"""

    if assessment.currency:
        currency_value = assessment.currency
    else:
        currency_fact = _fact(facts, "currency")
        currency_value = currency_fact.value if currency_fact else "待确认"

    device = _fact(facts, "device")
    verification = _fact(facts, "verification")
    presence = _fact(facts, "presence")
    document = _fact(facts, "id_document")

    applicant = assessment.person_label
    if assessment.relayed:
        applicant = f"{applicant}（同行者转述，须本人到场确认）"

    device_value = {
        "own": "自用设备",
        "loaner": "机场临时借用设备",
        "none": "未带设备",
    }.get(device.value if device else "", "待本人确认")

    verification_value = {
        "done": "本人已完成核验",
        "not_done": "本人未完成核验",
    }.get(verification.value if verification else "", "待本人确认")

    fields: dict[str, dict[str, str]] = {}
    for window in assessment.windows:
        if window == "P":
            fields[window] = {
                "办理人": applicant,
                "设备使用权": device_value,
                "身份核验": verification_value,
            }
        elif window == "S":
            presence_value = (
                "已说明本人到场" if presence is not None else "待本人确认到场"
            )
            document_value = (
                "本人证件" if document is not None else "待确认本人证件"
            )
            fields[window] = {
                "办理人": applicant,
                "设备使用权": device_value,
                "身份核验": verification_value,
            }
            fields[window]["到场与证件"] = f"{presence_value} / {document_value}"
        elif window == "C":
            fields[window] = {"办理人": applicant, "币别": currency_value}
        elif window == "I":
            review = assessment.open_facts or ["核对本人所需服务与资格"]
            fields[window] = {"办理人": applicant, "需复核事项": "；".join(review)}
    return fields


def _receipt_conditions(assessment: Assessment) -> list[Citation]:
    return [check.citation for check in assessment.checks if check.status != STATUS_WAIVED]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def build_briefing(
    materials: Materials,
    request_id: str,
    as_of: str | None = None,
    keep: tuple[str, ...] = (),
) -> Briefing:
    request = materials.requests.get(request_id)
    if request is None:
        raise KeyError(f"未知留言：{request_id}")
    scoped = materials_at(materials, as_of, keep)
    parsed = analyze_request(request.id, request.language, request.text)

    assessments = [assess_need(need, parsed, scoped) for need in parsed.needs]

    # 依赖关系：先办的服务仍缺资格信息时，说明它是否也挡住后续。
    for assessment in assessments:
        if not assessment.depends_on:
            continue
        prerequisite = next(
            (
                other
                for other in assessments
                if other.person == assessment.person
                and other.service == assessment.depends_on
                and other.polarity == "want"
            ),
            None,
        )
        if prerequisite is None:
            continue
        if prerequisite.open_facts:
            assessment.order_note = (
                f"须先办{prerequisite.service_label}；其仍缺"
                f"{'、'.join(prerequisite.open_facts)}，"
            )
            if assessment.open_facts:
                assessment.order_note += (
                    f"后续{assessment.service_label}也仍需"
                    f"{'、'.join(assessment.open_facts)}，不能因先办前项而免除。"
                )
            else:
                assessment.order_note += f"但{assessment.service_label}的条件已另行满足。"
        else:
            assessment.order_note = (
                f"可在{prerequisite.service_label}之后办理{assessment.service_label}。"
            )

    topics = {
        assessment.service for assessment in assessments if assessment.service != "unknown"
    }
    sources = current_sources(scoped, topics)
    restrictions = {
        (check.citation.zh_guide.id, check.citation.condition.key)
        for assessment in assessments
        for check in assessment.checks
        if check.status not in (STATUS_WAIVED, STATUS_SATISFIED, STATUS_NOTE)
    }
    gaps = [
        citation
        for citation in uncovered_citations(scoped, topics)
        if (citation.zh_guide.id, citation.condition.key) in restrictions
    ]

    assessments.sort(key=lambda item: item.sort_key)
    return Briefing(
        request=request,
        parsed=parsed,
        assessments=assessments,
        sources=sources,
        gaps=gaps,
        ordering=parsed.ordering,
        private_omitted=parsed.private_count,
        people=parsed.people,
        window_names={key: window.name for key, window in materials.windows.items()},
    )


# ---------------------------------------------------------------------------
# 文本呈现
# ---------------------------------------------------------------------------


def _render_assessment(
    assessment: Assessment, lines: list[str], window_names: dict[str, str]
) -> None:
    windows = "、".join(
        f"{window} {window_names.get(window, window)}" for window in assessment.windows
    )
    lines.append(
        f"  · {assessment.person_label}：{assessment.service_label}"
        f"（{assessment.state}；窗口：{windows}）"
    )
    if assessment.polarity == "decline":
        lines.append("      本人意思：不办此项。" + assessment.next_step)
        return
    for check in assessment.checks:
        line = f"      - {check.summary}：{check.status}"
        if check.evidence:
            line += f"（{check.evidence}）"
        lines.append(line)
    if assessment.open_facts:
        lines.append("      仍待本人确认：" + "、".join(dict.fromkeys(assessment.open_facts)))
    if assessment.order_note:
        lines.append("      顺序：" + assessment.order_note)
    for note in assessment.local_notes:
        lines.append("      窗口说明：" + note)
    lines.append("      下一步：" + assessment.next_step)


def render_briefing(briefing: Briefing) -> str:
    """把值班视图排成可打印的中文清单。"""

    lines: list[str] = []
    request = briefing.request
    lines.append(f"留言 {request.id}（原文语言 {briefing.parsed.content_language}，"
                 f"回执语言 {request.language}）")
    lines.append("原文：" + request.text)
    lines.append("")

    people = [
        label for key, label in briefing.people.items() if key != "self"
    ]
    if people:
        lines.append("涉及的人：" + "、".join(["旅客本人", *people]))
    lines.append("每人要办的事：")
    rendered = 0
    for assessment in briefing.assessments:
        rendered += 1
        _render_assessment(assessment, lines, briefing.window_names)
    if rendered == 0:
        lines.append("  · 未识别到明确的办理请求，请由咨询服务澄清。")

    order_pairs = [
        f"{briefing.parsed.people.get(person, person)}：先{_label(before)}，后{_label(after)}"
        for person, before, after in briefing.ordering
    ]
    if order_pairs:
        lines.append("")
        lines.append("可行顺序：")
        for pair in order_pairs:
            lines.append("  · " + pair)

    if briefing.sources:
        lines.append("")
        lines.append("引用（已核对的中文说明及对应译文）：" + "、".join(briefing.sources))
    if briefing.gaps:
        lines.append("待窗口人工解释（英文版未载明）：")
        for citation in briefing.gaps:
            lines.append(f"  · {citation.condition.summary} → {citation.gap_window}")
    if briefing.private_omitted:
        lines.append("")
        lines.append(f"已略去与本事项无关的私人信息 {briefing.private_omitted} 处。")

    handoffs = _collect_handoffs(briefing)
    if handoffs:
        lines.append("")
        lines.append("交给窗口的最小信息：")
        for window, fields in handoffs.items():
            lines.append(f"  [{window}]")
            for key, value in fields.items():
                lines.append(f"    {key}：{value}")
    return "\n".join(lines)


def _label(service: str) -> str:
    return SERVICE_LABELS.get(service, service)


def _collect_handoffs(briefing: Briefing) -> dict[str, dict[str, str]]:
    merged: dict[str, dict[str, str]] = {}
    for assessment in briefing.assessments:
        if assessment.polarity == "decline":
            continue
        for window, fields in assessment.handoff.items():
            bucket = merged.setdefault(window, {})
            for key, value in fields.items():
                if key not in bucket:
                    bucket[key] = value
                elif value not in bucket[key]:
                    bucket[key] += "；" + value
    # 把窗口代码换成名称。
    named: dict[str, dict[str, str]] = {}
    for window, fields in merged.items():
        named[f"{window} {briefing.window_names.get(window, window)}"] = fields
    return named

