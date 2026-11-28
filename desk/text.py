"""旅客留言的分句与语义标注。

这一层只回答“留言里的每个人各自说了什么”，不做办理判断：

* 原文语言与回执语言分开检测，``requests.language`` 只决定回执用语；
* 引语（“…” / "..."）和“小许说…”这类转述归属给被引用的人；
* 否定、替代请求、已完成的步骤、正在询问的步骤分别标记；
* 身份核验、设备使用权、可用号码等事实按“人 + 事实”保存，绝不跨人借用。

规则面向这套演练材料的中英文常见说法；它不追求通用自然语言理解，
但每一处判断都保留触发它的原句，便于值班员复核。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SERVICES = ("mobile_payment", "sim", "currency")

SERVICE_LABELS = {
    "mobile_payment": "开通移动支付",
    "sim": "办理手机卡",
    "currency": "现金兑换查询",
    "unknown": "需澄清的服务",
}

# 关键词按服务分组；同句多服务时按出现位置排序，不按分组顺序。
SERVICE_PATTERNS = {
    "mobile_payment": (
        r"移动支付|开支付|开通支付|激活支付|支付",
        r"mobile\s+payment|\bpayment\b|activate\s+payment|payment\s+activation",
    ),
    "sim": (
        r"手机卡|办卡|SIM|新号码|手机服务|号码",
        r"\bSIM\b|new\s+number|mobile\s+service|phone\s+number|\bnumber\b",
    ),
    "currency": (
        r"兑换|换钱|换汇|加元|欧元|美元|日元|人民币",
        r"currenc|exchange|\bCAD\b|\bEUR\b|\bUSD\b|\bdollars?\b",
    ),
}

NEGATION_ZH = re.compile(r"不|没|未|无|别|无需|不用|不再|并没|从未")
NEGATION_EN = re.compile(
    r"\b(?:not|no|never|without|isn't|doesn't|don't|didn't|hasn't|haven't|"
    r"no\s+longer)\b",
    re.IGNORECASE,
)
INQUIRY_ZH = re.compile(r"问|请问|想知|怎么|如何|是否|吗|多少")
INQUIRY_EN = re.compile(
    r"\?|\b(?:ask|asking|question|how|what|whether|wonder)\b", re.IGNORECASE
)
REQUEST_ZH = re.compile(r"想|要|需要|帮我|帮忙|开|办|激活|申请|换")
REQUEST_EN = re.compile(
    r"\b(?:want|need|would\s+like|activate|apply|help|request|open)\b", re.IGNORECASE
)
COMPLETED_ZH = re.compile(r"已经|已|完成|验过|验证过|办完|装好|弄好")
COMPLETED_EN = re.compile(
    r"\b(?:already|complete|completed|done|checked|verified|finished)\b", re.IGNORECASE
)
RESTRICTIVE = re.compile(r"只|仅|只是|\bonly\b|\binstead\b|而是", re.IGNORECASE)
ORDER_MARKER = re.compile(r"再|之后|然后|后开|先.*再|\bthen\b|\bafter\b", re.IGNORECASE)
PRIVATE_PATTERNS = re.compile(
    r"住|房间|房号|酒店|hotel|room\s+number|address|地址|护照号|passport"
)

VERIFICATION_DONE = re.compile(
    r"(?:已经|已|曾)?(?:亲自)?(?:完成|做过|通过)?(?:本人)?(?:身份)?核验(?:过|完成)?|"
    r"(?:已经|已)?(?:亲自)?验证过(?:身份)?|身份(?:已经|已)?(?:验证|核验)|"
    r"\b(?:i\s+have\s+)?(?:already\s+)?verified\s+(?:my\s+)?id\b|"
    r"\b(?:my\s+)?id\s+(?:was|is|has\s+been)\s+(?:checked|verified)\b|"
    r"\b(?:completed|done)\s+(?:my\s+)?(?:id\s+)?verification\b",
    re.IGNORECASE,
)
VERIFICATION_NOT_DONE = re.compile(
    r"(?:没|未|从未|没有)(?:做|完成|进行)?过?(?:本人)?(?:身份)?核验|"
    r"(?:没|未)(?:有)?验证过|"
    r"\b(?:has|have|had)\s+not\s+(?:verified|completed)\b|"
    r"\b(?:no|without)\s+(?:id\s+)?verification\b|"
    r"\bnot\s+verified\b|"
    r"\b(?:didn't|did\s+not)\s+(?:verify|check)\b",
    re.IGNORECASE,
)
DEVICE_LOANER = re.compile(
    r"机场(?:临时)?借用(?:的)?(?:设备|手机)|机场借来(?:的)?(?:设备|手机)|借来的设备|"
    r"temporary\s+airport\s+(?:phone|device|loaner)|airport\s+loaner|"
    r"\bloaner\s+(?:phone|device)\b|borrowed\s+(?:phone|device)",
    re.IGNORECASE,
)
DEVICE_OWN = re.compile(
    r"自用(?:的)?(?:设备|手机|号码)?|自己的手机|我自用的|"
    r"\bmy\s+own\s+(?:phone|device|number)\b|"
    r"\bown\s+(?:phone|device|number)\b|\bon\s+my\s+phone\b|"
    r"\bmy\s+phone\b|\bmy\s+device\b",
    re.IGNORECASE,
)
DEVICE_NONE = re.compile(
    r"没带(?:自己的)?(?:手机|设备)|没有(?:带)?手机|未带手机|"
    r"\b(?:didn't|did\s+not)\s+bring\s+(?:a\s+)?(?:phone|device)\b|"
    r"\bno\s+(?:phone|device)\b|\bwithout\s+(?:a\s+)?(?:phone|device)\b",
    re.IGNORECASE,
)
NUMBER_OWN = re.compile(
    r"自用(?:的)?号码|可使用的号码|已有(?:可用)?号码|本人(?:有)?号码|"
    r"\b(?:my\s+own|own)\s+reachable\s+number\b|\breachable\s+number\b|"
    r"\b(?:my\s+own|own)\s+number\b|\bhave\s+(?:a\s+)?(?:usable\s+)?number\b",
    re.IGNORECASE,
)
PRESENCE_YES = re.compile(
    r"本人到场|亲自到|本人来|本人前往|\bin\s+person\b|\bperson\s+present\b|"
    r"\bpresent\s+in\s+person\b",
    re.IGNORECASE,
)
ID_DOCUMENT_YES = re.compile(
    r"本人证件|带证件|出示证件|护照|身份证|\bown\s+id\b|\btheir\s+own\s+id\b|"
    r"\bshow\s+(?:their\s+)?id\b|\bwith\s+id\b",
    re.IGNORECASE,
)
CURRENCY_CODES = {
    "加元": "CAD",
    "欧元": "EUR",
    "美元": "USD",
    "日元": "JPY",
    "人民币": "CNY",
    "CAD": "CAD",
    "EUR": "EUR",
    "USD": "USD",
    "JPY": "JPY",
    "CNY": "CNY",
}

KINSHIP_EN = {
    "brother": "哥哥",
    "dad": "父亲",
    "father": "父亲",
    "mother": "母亲",
    "mum": "母亲",
    "mom": "母亲",
    "sister": "姐姐",
    "companion": "同行者",
    "friend": "同伴",
}
KINSHIP_ZH = (
    "哥哥", "弟弟", "姐姐", "妹妹", "父亲", "母亲", "爸爸", "妈妈",
    "同伴", "同行者",
)
STOP_LABELS = {"我们", "他们", "本人", "同行", "同伴", "同行者", "顺便"}

PRONOUN_ZH = re.compile(r"他|她")
PRONOUN_EN = re.compile(r"\b(?:he|she|his|her|him|they|their)\b", re.IGNORECASE)
FIRST_PERSON = re.compile(
    r"我|我们|我的|本人|\bI\b|\bmy\b|\bme\b|\bwe\b|\bour\b", re.IGNORECASE
)

QUOTE_RE = re.compile(r"“[^”]*”|\"[^\"]*\"|「[^」]*」|『[^』]*』")
ATTRIBUTION_ZH = re.compile(r"^(.{1,8}?)(?:说|表示|提到)[:：，,]?\s*$")
ATTRIBUTION_EN = re.compile(
    r"^(.*?)\b(?:says?|said|asks?|asked|tells?|told)\b[:,]?\s*$", re.IGNORECASE
)
REPORTED_ZH = re.compile(r"^([一-鿿]{1,8}?)(?:说|表示|提到)(?!明)(.+)$")


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class ServiceMention:
    service: str
    text: str
    pos: int
    negated: bool = False
    restrictive: bool = False


@dataclass
class FactMention:
    name: str
    value: str
    text: str


@dataclass
class Clause:
    index: int
    text: str
    subject: str | None = None
    beneficiary: str | None = None
    topic_person: str | None = None
    relayed: bool = False
    relay_speaker: str | None = None
    services: list[ServiceMention] = field(default_factory=list)
    facts: list[FactMention] = field(default_factory=list)
    inquiry: bool = False
    request: bool = False
    completed: bool = False
    private: bool = False
    ordering: bool = False
    raw: str = ""

    @property
    def applicant(self) -> str | None:
        return self.beneficiary or self.topic_person or self.subject


@dataclass
class Fact:
    name: str
    value: str
    quote: str
    relayed: bool = False
    relay_speaker: str | None = None


@dataclass
class Need:
    applicant: str
    applicant_label: str
    service: str
    polarity: str  # want / decline
    inquiry: bool
    relayed: bool
    fragments: list[str] = field(default_factory=list)
    currency: str | None = None
    replaces: str | None = None  # 被替代的服务键
    depends_on: str | None = None  # 必须先办的服务键
    notes: list[str] = field(default_factory=list)
    clause_indices: list[int] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return (self.applicant, self.service)


@dataclass
class ParsedRequest:
    request_id: str
    receipt_language: str
    content_language: str
    people: dict[str, str]
    clauses: list[Clause]
    needs: list[Need]
    facts: dict[str, dict[str, Fact]]
    private_count: int
    alternatives: list[str]
    ordering: list[tuple[str, str, str]]  # (person, before_service, after_service)


# ---------------------------------------------------------------------------
# 语言与分句
# ---------------------------------------------------------------------------


def detect_language(text: str) -> str:
    """按汉字与拉丁字母的数量判断原文语言，与回执语言无关。"""

    cjk = len(re.findall(r"[一-鿿]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk >= latin else "en"


def _split_sentences(text: str) -> list[str]:
    parts = re.split(
        r"[。！？；，;]|(?<=[.!?])\s+|\band\b|\bbut\b", text, flags=re.IGNORECASE
    )
    cleaned = []
    for part in parts:
        if part is None:
            continue
        part = part.strip().strip(" ，,。；;：:.")
        if part:
            cleaned.append(part)
    return cleaned


def _split_units(text: str) -> list[str]:
    """先按引号切块，再按句读切句；引号内容保持完整。"""

    units: list[str] = []
    position = 0
    for match in QUOTE_RE.finditer(text):
        units.extend(_split_sentences(text[position : match.start()]))
        units.append(match.group(0))
        position = match.end()
    units.extend(_split_sentences(text[position:]))
    return units


class _People:
    """把同一留言里的称呼归并到稳定的键上。"""

    def __init__(self) -> None:
        self.labels: dict[str, str] = {"self": "旅客本人"}
        self.last_third: str | None = None

    def key_for(self, label: str) -> str:
        label = label.strip()
        for key, existing in self.labels.items():
            if existing == label:
                return key
        key = "self" if label == "旅客本人" else f"p:{label}"
        self.labels[key] = label
        if key != "self":
            self.last_third = key
        return key


NAME_AFTER_HELP = re.compile(
    r"(?:帮|给|为|替)(?:同行的|同伴的?|同行者)?"
    r"([一-鿿]{1,2})(?=开|办|换|说|问|想|没|已|要|需|，|。|$)"
)
NAME_BEFORE_SAY = re.compile(r"([一-鿿]{2,3})(?=说|问|表示)")
NAME_XIAO = re.compile(r"(小[一-鿿])")


def _discover_people(text: str, people: _People) -> None:
    """只从明确的称谓或“帮/给/为 X 办…”结构里取人，避免把普通词当姓名。"""

    for english, chinese in KINSHIP_EN.items():
        if re.search(rf"\b(?:my\s+)?{english}\b", text, re.IGNORECASE):
            people.key_for(chinese)
    for kinship in KINSHIP_ZH:
        if kinship in text:
            people.key_for(kinship)
    for match in NAME_XIAO.finditer(text):
        people.key_for(match.group(1))
    for match in NAME_AFTER_HELP.finditer(text):
        candidate = match.group(1)
        if candidate not in STOP_LABELS and not candidate.startswith(("开", "办", "换")):
            people.key_for(candidate)
    for match in NAME_BEFORE_SAY.finditer(text):
        candidate = match.group(1)
        if candidate not in STOP_LABELS and not candidate.startswith(("我", "他", "她", "顺便")):
            people.key_for(candidate)


def _find_name(text: str, people: _People) -> str | None:
    for key, label in sorted(people.labels.items(), key=lambda item: -len(item[1])):
        if key == "self" or not label:
            continue
        if label in text or (
            label in KINSHIP_EN.values()
            and any(
                re.search(rf"\b{english}\b", text, re.IGNORECASE)
                for english, chinese in KINSHIP_EN.items()
                if chinese == label
            )
        ):
            people.last_third = key
            return key
    return None


def _detect_services(text: str) -> list[ServiceMention]:
    mentions: list[ServiceMention] = []
    seen: set[tuple[str, int, int]] = set()
    for service in SERVICES:
        zh_pattern, en_pattern = SERVICE_PATTERNS[service]
        for pattern in (zh_pattern, en_pattern):
            for match in re.finditer(pattern, text, re.IGNORECASE):
                signature = (service, match.start(), match.end())
                if signature in seen:
                    continue
                seen.add(signature)
                before = text[max(0, match.start() - 30) : match.start()]
                after = text[match.end() : match.end() + 8]
                negated = bool(NEGATION_ZH.search(before) or NEGATION_EN.search(before))
                if re.search(
                    r"not\s+applying\s+for\s+(?:a\s+)?$", before, re.IGNORECASE
                ):
                    negated = True
                if re.search(
                    r"no\s+longer\s+(?:need|want)\s+(?:a\s+)?(?:new\s+)?$",
                    before,
                    re.IGNORECASE,
                ):
                    negated = True
                if re.search(r"(?:不用|不需|无须|无需|不|没|未)\s*$", before) and re.search(
                    r"^[一-鿿]", after
                ):
                    negated = True
                mentions.append(
                    ServiceMention(
                        service=service,
                        text=text,
                        pos=match.start(),
                        negated=negated,
                        restrictive=bool(RESTRICTIVE.search(text)),
                    )
                )
    mentions.sort(key=lambda mention: mention.pos)
    # 同一服务在句内只保留一次；否定优先，位置取最早。
    unique: dict[str, ServiceMention] = {}
    for mention in mentions:
        existing = unique.get(mention.service)
        if existing is None:
            unique[mention.service] = mention
        elif mention.negated and not existing.negated:
            existing.negated = True
    return sorted(unique.values(), key=lambda mention: mention.pos)


def _detect_facts(text: str) -> list[FactMention]:
    facts: list[FactMention] = []
    if VERIFICATION_NOT_DONE.search(text):
        facts.append(FactMention("verification", "not_done", text))
    elif VERIFICATION_DONE.search(text):
        facts.append(FactMention("verification", "done", text))
    if DEVICE_LOANER.search(text):
        facts.append(FactMention("device", "loaner", text))
    elif DEVICE_NONE.search(text):
        facts.append(FactMention("device", "none", text))
    elif DEVICE_OWN.search(text):
        facts.append(FactMention("device", "own", text))
    if NUMBER_OWN.search(text):
        facts.append(FactMention("number", "own", text))
    if PRESENCE_YES.search(text):
        facts.append(FactMention("presence", "yes", text))
    if ID_DOCUMENT_YES.search(text):
        facts.append(FactMention("id_document", "yes", text))
    for token, code in CURRENCY_CODES.items():
        if re.search(rf"(?<![A-Za-z]){re.escape(token)}(?![A-Za-z])", text):
            facts.append(FactMention("currency", code, text))
            break
    return facts


def _extract_beneficiary(text: str, people: _People) -> str | None:
    match = NAME_AFTER_HELP.search(text)
    if match:
        candidate = match.group(1)
        if candidate not in STOP_LABELS and not candidate.startswith(("开", "办", "换")):
            return people.key_for(candidate)
    if re.search(r"(?:帮|给|为|替)(?:同行的|同伴|同行者)", text):
        return people.key_for("同行者")
    return None


def _extract_topic(text: str, people: _People) -> str | None:
    for key, label in sorted(people.labels.items(), key=lambda item: -len(item[1])):
        if key == "self" or not label:
            continue
        if re.search(
            rf"(?:问|关于)\s*(?:我的|我)?\s*{re.escape(label)}", text
        ):
            return key
    english = re.search(
        r"(?:asking\s+about|about)\s+(?:my\s+)?([A-Za-z]+)", text, re.IGNORECASE
    )
    if english:
        word = english.group(1).lower()
        if word in KINSHIP_EN:
            return people.key_for(KINSHIP_EN[word])
    return None


def _resolve_subject(
    text: str,
    people: _People,
    previous_subject: str | None,
    quoted_person: str | None,
) -> tuple[str | None, str | None, str | None]:
    """返回 (subject, beneficiary, topic_person)。"""

    topic = _extract_topic(text, people)
    beneficiary = _extract_beneficiary(text, people)

    if quoted_person is not None:
        people.last_third = quoted_person
        return quoted_person, None, None

    if beneficiary is not None:
        # 说话人替被帮的人发问；“我”仍是说话人，被帮的人才是实际办理人。
        # 例外：被帮的人没有到场、说话人只是代为转述，此时主语仍是被帮的人。
        speaker_present = not re.search(
            r"没带(?:自己的)?(?:手机|设备)|没有(?:带)?手机|未带手机|"
            r"didn't\s+bring|did\s+not\s+bring",
            text,
            re.IGNORECASE,
        )
        if speaker_present and FIRST_PERSON.search(text) and not re.search(
            r"\b(?:he|she|his|her)\b|他|她", text, re.IGNORECASE
        ):
            subject = "self"
        elif speaker_present:
            subject = _find_explicit_subject(text, people, previous_subject)
        else:
            subject = beneficiary
        people.last_third = beneficiary
        return subject, beneficiary, None

    if topic is not None:
        people.last_third = topic
        return topic, None, topic

    subject = _find_explicit_subject(text, people, previous_subject)
    return subject, None, None


def _find_explicit_subject(
    text: str, people: _People, previous_subject: str | None
) -> str | None:
    if re.search(r"\b(?:his|her)\b", text, re.IGNORECASE):
        return people.last_third or previous_subject
    name = _find_name(text, people)
    if name is not None:
        return name
    if PRONOUN_ZH.search(text) or re.search(r"\b(?:he|she|they)\b", text, re.IGNORECASE):
        return people.last_third or previous_subject
    if FIRST_PERSON.search(text):
        return "self"
    return previous_subject


def _extract_quote_person(prefix: str, people: _People) -> str | None:
    match = ATTRIBUTION_ZH.match(prefix.strip()) or ATTRIBUTION_EN.match(prefix.strip())
    if not match:
        return None
    raw = match.group(1).strip()
    raw = re.sub(r"^(?:my|the)\s+", "", raw, flags=re.IGNORECASE)
    if not raw or raw in ("我", "I"):
        return "self"
    for english, chinese in KINSHIP_EN.items():
        if re.search(rf"\b{english}\b", raw, re.IGNORECASE):
            return people.key_for(chinese)
    for kinship in KINSHIP_ZH:
        if kinship in raw:
            return people.key_for(kinship)
    return people.key_for(raw)


def analyze_request(request_id: str, receipt_language: str, text: str) -> ParsedRequest:
    people = _People()
    _discover_people(text, people)

    clauses: list[Clause] = []
    private_count = 0
    previous_subject: str | None = "self"
    pending_quote_person: str | None = None

    for unit in _split_units(text):
        if QUOTE_RE.fullmatch(unit):
            inner = unit[1:-1].strip()
            quoted_person = pending_quote_person or people.key_for("同行者")
            subject, beneficiary, topic = _resolve_subject(
                inner, people, previous_subject, quoted_person
            )
            clause = _make_clause(
                len(clauses), unit, subject, beneficiary, topic, True,
                quoted_person, inner,
            )
            clauses.append(clause)
            previous_subject = clause.subject or previous_subject
            pending_quote_person = None
            continue

        reported = REPORTED_ZH.match(unit)
        if reported and not unit.endswith("说"):
            speaker_raw = reported.group(1)
            speaker = _quote_person_from_raw(speaker_raw, people)
            body = reported.group(2)
            subject, beneficiary, topic = _resolve_subject(
                body, people, previous_subject, speaker
            )
            clause = _make_clause(
                len(clauses), unit, subject, beneficiary, topic, True, speaker, body
            )
            clauses.append(clause)
            previous_subject = clause.subject or previous_subject
            continue

        quote_person = _extract_quote_person(unit, people)
        if quote_person is not None:
            pending_quote_person = quote_person
            continue

        subject, beneficiary, topic = _resolve_subject(
            unit, people, previous_subject, None
        )
        clause = _make_clause(
            len(clauses), unit, subject, beneficiary, topic, False, None, unit
        )
        if clause.private:
            private_count += 1
        clauses.append(clause)
        previous_subject = clause.subject or previous_subject

    facts = _collect_facts(clauses)
    needs = _build_needs(clauses, facts, people)
    alternatives = [
        f"{need.applicant_label}：不再{_plain(need.replaces)}，改为{_plain(need.service)}"
        for need in needs
        if need.replaces
    ]
    ordering = _ordering(clauses, needs)

    return ParsedRequest(
        request_id=request_id,
        receipt_language=receipt_language,
        content_language=detect_language(text),
        people=people.labels,
        clauses=clauses,
        needs=needs,
        facts=facts,
        private_count=private_count,
        alternatives=alternatives,
        ordering=ordering,
    )


def _quote_person_from_raw(raw: str, people: _People) -> str:
    for english, chinese in KINSHIP_EN.items():
        if re.search(rf"\b{english}\b", raw, re.IGNORECASE):
            return people.key_for(chinese)
    for kinship in KINSHIP_ZH:
        if kinship in raw:
            return people.key_for(kinship)
    return people.key_for(raw.strip() or "同行者")


def _plain(service: str) -> str:
    return {
        "mobile_payment": "开通移动支付",
        "sim": "办理手机卡",
        "currency": "现金兑换查询",
    }.get(service, service)


def _make_clause(
    index: int,
    raw: str,
    subject: str | None,
    beneficiary: str | None,
    topic: str | None,
    relayed: bool,
    relay_speaker: str | None,
    body: str,
) -> Clause:
    services = _detect_services(body)
    facts = _detect_facts(body)
    inquiry = bool(INQUIRY_ZH.search(body) or INQUIRY_EN.search(body))
    request = bool(REQUEST_ZH.search(body) or REQUEST_EN.search(body))
    completed = bool(COMPLETED_ZH.search(body) or COMPLETED_EN.search(body))
    private = bool(PRIVATE_PATTERNS.search(body)) and not services and not facts
    return Clause(
        index=index,
        text=raw,
        subject=subject,
        beneficiary=beneficiary,
        topic_person=topic,
        relayed=relayed,
        relay_speaker=relay_speaker,
        services=services,
        facts=facts,
        inquiry=inquiry,
        request=request,
        completed=completed,
        private=private,
        ordering=bool(ORDER_MARKER.search(body)),
        raw=body,
    )


def _collect_facts(clauses: list[Clause]) -> dict[str, dict[str, Fact]]:
    facts: dict[str, dict[str, Fact]] = {}
    for clause in clauses:
        person = clause.applicant
        if person is None:
            continue
        for mention in clause.facts:
            person_facts = facts.setdefault(person, {})
            existing = person_facts.get(mention.name)
            # 明确的“未完成”优先于模糊的正面说法；否定只在本人句子里生效。
            if existing is None or mention.value == "not_done":
                person_facts[mention.name] = Fact(
                    name=mention.name,
                    value=mention.value,
                    quote=clause.raw,
                    relayed=clause.relayed,
                    relay_speaker=clause.relay_speaker,
                )
    return facts


def _build_needs(
    clauses: list[Clause], facts: dict[str, dict[str, Fact]], people: _People
) -> list[Need]:
    needs: list[Need] = []
    pending_topic: dict[str, Clause] = {}

    for clause in clauses:
        if clause.topic_person and clause.inquiry and not clause.services:
            pending_topic[clause.topic_person] = clause
            continue
        if clause.private:
            continue
        for mention in clause.services:
            applicant = clause.applicant or "self"
            if mention.negated:
                polarity = "decline"
            else:
                # 纯事实陈述（“我有可用号码”）不产生请求；
                # 已完成且没有询问/请求的步骤也不重复办理。
                if not (clause.request or clause.inquiry):
                    continue
                if clause.completed and not clause.inquiry:
                    continue
                polarity = "want"
            relayed = clause.relayed or applicant != "self"
            need = Need(
                applicant=applicant,
                applicant_label=people.labels.get(applicant, applicant),
                service=mention.service,
                polarity=polarity,
                inquiry=clause.inquiry,
                relayed=relayed,
                fragments=[clause.raw],
                clause_indices=[clause.index],
                notes=[],
            )
            needs.append(need)

    merged: dict[tuple[str, str], Need] = {}
    for need in needs:
        existing = merged.get(need.key)
        if existing is None:
            merged[need.key] = need
            continue
        for fragment in need.fragments:
            if fragment not in existing.fragments:
                existing.fragments.append(fragment)
        existing.clause_indices.extend(need.clause_indices)
        existing.inquiry = existing.inquiry or need.inquiry
        existing.relayed = existing.relayed or need.relayed
        if need.polarity == "decline":
            existing.polarity = "decline"

    # “我爸爸怎么样”这类只问人、不说服务的句子，用已知事实补全服务。
    for person, clause in pending_topic.items():
        person_facts = facts.get(person, {})
        verification = person_facts.get("verification")
        device = person_facts.get("device")
        service = "unknown"
        inferred = False
        if verification is not None or device is not None:
            service = "mobile_payment"
            inferred = True
        key = (person, service)
        if key in merged:
            merged[key].inquiry = True
            continue
        merged[key] = Need(
            applicant=person,
            applicant_label=people.labels.get(person, person),
            service=service,
            polarity="want",
            inquiry=True,
            relayed=True,
            fragments=[clause.raw],
            clause_indices=[clause.index],
            notes=(
                ["服务由同行者转述的核验/设备情况推定，需本人确认"]
                if inferred
                else ["留言未说明要办的服务，需向本人澄清"]
            ),
        )

    result = list(merged.values())

    # 替代请求：同一人先否定 A，又以限制语气提出 B。
    declines = [need for need in result if need.polarity == "decline"]
    for need in result:
        if need.polarity != "want":
            continue
        for decline in declines:
            if decline.applicant != need.applicant or decline.service == need.service:
                continue
            restrictive = any(RESTRICTIVE.search(frag) for frag in need.fragments)
            superseded = any(
                re.search(r"no\s+longer|不再", frag, re.IGNORECASE)
                for frag in decline.fragments
            )
            if need.replaces is None and (restrictive or superseded):
                need.replaces = decline.service

    for need in result:
        if need.service == "currency":
            for fact in facts.get(need.applicant, {}).values():
                if fact.name == "currency":
                    need.currency = fact.value
        if need.service == "unknown" and not any(
            "需向本人澄清" in note for note in need.notes
        ):
            need.notes.append("留言未说明要办的服务，需向本人澄清")

    return result


def _ordering(
    clauses: list[Clause], needs: list[Need]
) -> list[tuple[str, str, str]]:
    ordering: list[tuple[str, str, str]] = []
    for clause in clauses:
        services = [m.service for m in clause.services if not m.negated]
        if len(services) >= 2 and clause.ordering:
            applicant = clause.applicant or "self"
            for before, after in zip(services, services[1:]):
                ordering.append((applicant, before, after))
                for need in needs:
                    if need.applicant == applicant and need.service == after:
                        need.depends_on = before
    return ordering


def minimal_fragment(text: str, service: str) -> str:
    """从多服务句里截出与当前窗口有关的最小片段。"""

    parts = re.split(
        r"再|之后|然后|后开|\bthen\b|\bafter\b", text, flags=re.IGNORECASE
    )
    if service == "sim":
        for part in parts:
            if re.search(r"手机卡|办卡|SIM|新号码|number", part, re.IGNORECASE):
                return part.strip(" ，,。；;.")
    if service == "mobile_payment":
        for part in parts:
            if re.search(r"支付|payment|activate|开通", part, re.IGNORECASE):
                return part.strip(" ，,。；;.")
    return text
