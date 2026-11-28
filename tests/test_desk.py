"""值班工具的核心行为测试。

覆盖：原文/回执语言分离、代问与引语归属、否定与替代、已办 vs 询问、
按人隔离的条件、并行办理、顺序依赖、译文缺口、窗口最小信息、
以及回执的沿用/重审/已交付回查。
"""

import unittest
from pathlib import Path

from desk.handoff import review_handoff, review_handoffs
from desk.intake import build_briefing
from desk.materials import load_materials
from desk.references import cite, current_sources, effective_chain
from desk.text import analyze_request

ROOT = Path(__file__).resolve().parents[1]


class ParserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = load_materials(ROOT)

    def parsed(self, request_id):
        request = self.materials.requests[request_id]
        return analyze_request(request.id, request.language, request.text)

    def test_receipt_language_differs_from_content(self):
        r1 = self.parsed("r1")
        r2 = self.parsed("r2")
        self.assertEqual(r1.receipt_language, "en")
        self.assertEqual(r1.content_language, "zh")
        self.assertEqual(r2.receipt_language, "zh")
        self.assertEqual(r2.content_language, "en")

    def test_quoted_words_belong_to_speaker(self):
        r2 = self.parsed("r2")
        brother = [need for need in r2.needs if need.applicant_label == "哥哥"]
        self.assertEqual(len(brother), 1)
        self.assertTrue(brother[0].relayed)
        # 旅客本人明确不要新号码，不能把哥哥的“只要 SIM”算到本人头上。
        self_need = r2.needs
        own_sim = [
            need for need in self_need
            if need.applicant == "self" and need.service == "sim"
        ]
        self.assertTrue(all(need.polarity == "decline" for need in own_sim))

    def test_negation_and_alternative(self):
        r2 = self.parsed("r2")
        payment = [
            need for need in r2.needs
            if need.applicant == "self" and need.service == "mobile_payment"
        ]
        self.assertEqual(len(payment), 1)
        self.assertEqual(payment[0].replaces, "sim")
        self.assertTrue(payment[0].inquiry)

    def test_completed_step_is_not_a_new_request(self):
        r4 = self.parsed("r4")
        self.assertFalse(
            any(need.service == "mobile_payment" and need.applicant == "self"
                for need in r4.needs),
            "本人手机上已完成设置，不应被当成新的开通请求",
        )

    def test_three_person_relay(self):
        r3 = self.parsed("r3")
        labels = {need.applicant_label for need in r3.needs}
        self.assertIn("小许", labels)
        xiaoxu = [need for need in r3.needs if need.applicant_label == "小许"]
        self.assertTrue(any(need.service == "currency" and need.polarity == "decline"
                            for need in xiaoxu))
        self.assertTrue(any(need.service == "sim" and need.polarity == "want"
                            for need in xiaoxu))
        self.assertTrue(any(need.service == "mobile_payment" and need.depends_on == "sim"
                            for need in xiaoxu))

    def test_private_detail_not_a_service(self):
        r3 = self.parsed("r3")
        self.assertEqual(r3.private_count, 1)
        self.assertFalse(any("房" in fragment for need in r3.needs
                             for fragment in need.fragments))


class BriefingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = load_materials(ROOT)

    def assessment(self, briefing, label, service):
        for item in briefing.assessments:
            if item.person_label == label and item.service == service:
                return item
        self.fail(f"未找到 {label}/{service}")

    def test_helper_is_real_applicant(self):
        briefing = build_briefing(self.materials, "r1")
        payment = self.assessment(briefing, "明", "mobile_payment")
        self.assertEqual(payment.windows, ["I"])
        # 伴随旅客的自用手机不能算成明的设备。
        self.assertTrue(any("own_device" == check.key for check in payment.checks))
        device = next(check for check in payment.checks if check.key == "own_device")
        self.assertIn("借用", device.evidence or "")

    def test_relayed_verification_is_not_confirmed(self):
        briefing = build_briefing(self.materials, "r1")
        payment = self.assessment(briefing, "明", "mobile_payment")
        verification = next(c for c in payment.checks if c.key == "verification")
        self.assertEqual(verification.status, "同行者转述，待本人确认")
        self.assertTrue(any("身份核验" in fact for fact in payment.open_facts))

    def test_parallel_work_not_held_up(self):
        briefing = build_briefing(self.materials, "r1")
        currency = self.assessment(briefing, "旅客本人", "currency")
        self.assertEqual(currency.state, "可继续办理")
        self.assertEqual(currency.currency, "CAD")

    def test_own_number_satisfies_device_condition(self):
        briefing = build_briefing(self.materials, "r2")
        payment = self.assessment(briefing, "旅客本人", "mobile_payment")
        skip = next(c for c in payment.checks if c.key == "skip_sim")
        self.assertEqual(skip.status, "已满足，无需办卡")
        self.assertEqual(payment.state, "可受理，待本人补一项确认")

    def test_sim_needs_in_person_and_id(self):
        briefing = build_briefing(self.materials, "r2")
        sim = self.assessment(briefing, "哥哥", "sim")
        self.assertIn("本人到场", "、".join(sim.open_facts))

    def test_prerequisite_gap_blocks_follow_up(self):
        briefing = build_briefing(self.materials, "r3")
        payment = self.assessment(briefing, "小许", "mobile_payment")
        self.assertIsNotNone(payment.order_note)
        self.assertIn("须先办办理手机卡", payment.order_note)
        self.assertIn("不能因先办前项而免除", payment.order_note)

    def test_person_scoped_facts(self):
        """小许未核验，不能把旅客本人的核验结果算给她。"""
        briefing = build_briefing(self.materials, "r3")
        payment = self.assessment(briefing, "小许", "mobile_payment")
        verification = next(c for c in payment.checks if c.key == "verification")
        self.assertEqual(verification.status, "明确不符，须先处理")

    def test_payment_recheck_desk_for_loaner(self):
        briefing = build_briefing(self.materials, "r4")
        payment = self.assessment(briefing, "父亲", "mobile_payment")
        self.assertEqual(payment.state, "改由咨询台预约核对，不直接开通")
        self.assertEqual(payment.windows, ["I"])

    def test_handoff_minimal_fields(self):
        briefing = build_briefing(self.materials, "r3")
        currency = self.assessment(briefing, "旅客本人", "currency")
        self.assertEqual(currency.handoff["C"], {"办理人": "旅客本人", "币别": "EUR"})
        for fields in currency.handoff.values():
            self.assertFalse(any("房" in value for value in fields.values()))

    def test_handoff_cleared_of_private_note(self):
        briefing = build_briefing(self.materials, "r1")
        self.assertEqual(briefing.private_omitted, 0)
        all_values = [
            value
            for assessment in briefing.assessments
            for fields in assessment.handoff.values()
            for value in fields.values()
        ]
        self.assertFalse(any("自用" in value and "手机" in value for value in all_values))


class ReferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = load_materials(ROOT)

    def test_english_missing_condition_is_flagged(self):
        conditions = {c.key: c for topic in ("mobile_payment",)
                      for c in __import__("desk.references", fromlist=["CONDITIONS"]).CONDITIONS.values()
                      if c.service == topic}
        citation = cite(conditions["verification"], self.materials)
        self.assertTrue(citation.gap)
        self.assertEqual(citation.gap_window, "「支付协助」窗口")

    def test_english_missing_exception_not_wider_policy(self):
        """p1e 没有写“已有可用号码可跳过手机卡”，不得解释成允许跳过。"""
        import desk.references as refs
        citation = cite(refs.CONDITIONS["skip_sim"], self.materials)
        self.assertTrue(citation.gap)
        self.assertIn("不得按缺文放宽", citation.describe())

    def test_correction_chain(self):
        chain = effective_chain(self.materials, "移动支付")
        self.assertEqual([guide.id for guide in chain], ["p1", "p2"])

    def test_desk_local_guide_not_merged(self):
        import desk.references as refs
        citation = cite(refs.CONDITIONS["desk_handset"], self.materials)
        self.assertTrue(citation.gap)
        self.assertIsNone(citation.en_text)
        self.assertIn("只适用于", citation.scope_note)

    def test_current_sources_only_verified_pairs(self):
        sources = current_sources(self.materials, {"mobile_payment", "currency"})
        self.assertIn("p2", sources)
        self.assertIn("p2e", sources)
        # 窗口本地英文说明 s2 不属于已核对的中文译文，不得混入引用。
        self.assertNotIn("s2", sources)


class HandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = load_materials(ROOT)

    def review(self, handoff_id):
        return review_handoff(self.materials, self.materials.handoffs[handoff_id])

    def test_draft_with_window_change_needs_rereview(self):
        review = self.review("h1")
        self.assertEqual(review.outcome, "rereview")
        reasons = " ".join(review.reasons)
        self.assertIn("I", reasons)
        self.assertIn("不能直接沿用", reasons)

    def test_sent_is_historical(self):
        review = self.review("h2")
        self.assertEqual(review.outcome, "historical")
        self.assertTrue(any("不追溯改写" in reason for reason in review.reasons))

    def test_unchanged_result_keeps_judgement(self):
        review = self.review("h3")
        self.assertEqual(review.outcome, "unchanged")
        self.assertTrue(any("保留原判断" in reason for reason in review.reasons))

    def test_all_handoffs_reviewed(self):
        reviews = review_handoffs(self.materials)
        self.assertEqual({r.handoff.id for r in reviews}, {"h1", "h2", "h3"})


class MaterialsStillValidTest(unittest.TestCase):
    """原有资料校验必须继续通过。"""

    def test_load(self):
        materials = load_materials(ROOT)
        self.assertEqual(len(materials.windows), 4)
        self.assertEqual(len(materials.guides), 9)


if __name__ == "__main__":
    unittest.main()
