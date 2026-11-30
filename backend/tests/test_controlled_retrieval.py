"""受控调阅 + 结题引用 验收场景测试。

场景主线（对应需求末段）：两个研究组用同件纺织品（唐代印花绢 / ARCH-0007），
给甲组调阅 1 至 4 页并在结题办理中收回第 4 页；随后乙组尝试引用同页，
核对实际可办（当下资格）和历史证据（核准快照与结题回执）。
"""
from __future__ import annotations

import unittest

from app.services import service_for
from app.services.pages import format_pages, parse_pages
from app.store import store

ARCHIVE_NO = "ARCH-0007"
CRED_A = "RC-2026-0001"   # 甲组凭据：1-4 页，已核准
CRED_B = "RC-2026-0002"   # 乙组凭据：5-8 页，待核准
TOPIC_A = "唐代印花绢织造工艺研究"
TOPIC_B = "唐代印花绢染料成分分析"
GROUP_A = "丝织品研究甲组"
GROUP_B = "丝织品研究乙组"


class PageRangeTest(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(parse_pages("1-4"), {1, 2, 3, 4})
        self.assertEqual(parse_pages("1,3，5-7"), {1, 3, 5, 6, 7})
        self.assertEqual(parse_pages(""), set())
        self.assertEqual(format_pages({1, 2, 3, 4}), "1-4")
        self.assertEqual(format_pages({1, 2, 4, 7, 8}), "1-2,4,7-8")
        self.assertEqual(format_pages(set()), "")


class ControlledRetrievalTest(unittest.TestCase):
    def setUp(self):
        store.reset()
        self.archives = service_for("archive_doc")
        self.research = service_for("research")
        self.credentials = service_for("research_credential")
        self.citations = service_for("archive_citation")
        self.topic_a = next(r for r in store.rows("research") if r["研究课题"] == TOPIC_A)
        self.topic_b = next(r for r in store.rows("research") if r["研究课题"] == TOPIC_B)

    # ---------- 工具 ----------

    def create_citation(self, no, topic, group, pages, credential):
        return self.citations.create_entry({
            "引用编号": no, "研究课题": topic, "课题组": group,
            "档案编号": ARCHIVE_NO, "引用页码": pages, "凭据编号": credential,
            "核准快照": "", "备注说明": "",
        })

    def credential_row(self, no=CRED_A):
        return self.credentials.find_by_no(no)

    def citation_row(self, no):
        return next(r for r in store.rows("archive_citation") if r["引用编号"] == no)

    # ---------- 1. 凭据核准与正式引用 ----------

    def test_grant_credential_and_formal_citation(self):
        entry, errors = self.create_citation("CIT-A1", TOPIC_A, GROUP_A, "1-4", CRED_A)
        self.assertEqual(errors, [])
        self.assertEqual(entry["status"], "已引用")
        # 核准快照留存当时批准的档案编号及页码
        self.assertEqual(entry["核准快照"], "ARCH-0007第1-4页（凭据RC-2026-0001核准）")
        self.assertEqual(entry["approved_pages"], [1, 2, 3, 4])

    def test_citation_beyond_scope_rejected(self):
        entry, errors = self.create_citation("CIT-A2", TOPIC_A, GROUP_A, "1-5", CRED_A)
        self.assertIsNone(entry)
        self.assertIn("超出凭据当前有效范围", errors[0])

    def test_credential_approval_requires_archived_doc(self):
        entry, errors = self.credentials.create_entry({
            "凭据编号": "RC-X", "课题组": GROUP_A, "关联档案": "ARCH-0002",
            "获准页码": "1-2", "调阅用途": "测试", "签发日期": "2026-11-30",
            "已收回页码": "", "备注说明": "",
        })
        self.assertEqual(errors, [])
        _, message = self.credentials.run_action(entry["id"], "核准凭据")
        self.assertIn("未归档不能核准调阅", message)  # ARCH-0002 仍是待审核

    # ---------- 2. 越权提交：旁组拿此凭据引用 ----------

    def test_cross_group_credential_abuse_blocked_at_registration(self):
        entry, errors = self.create_citation("CIT-B1", TOPIC_B, GROUP_B, "1-4", CRED_A)
        self.assertIsNone(entry)
        self.assertIn("越权提交", errors[0])

    def test_cross_group_abuse_blocked_at_closure(self):
        # 模拟历史遗留脏数据：乙组课题下挂着用甲组凭据办的“已引用”记录
        store.rows("archive_citation").append({
            "id": 900, "status": "已引用", "pending": True, "abnormal": False,
            "引用编号": "CIT-DIRTY", "研究课题": TOPIC_B, "课题组": GROUP_B,
            "档案编号": ARCHIVE_NO, "引用页码": "1-2", "凭据编号": CRED_A,
            "核准快照": "ARCH-0007第1-4页（凭据RC-2026-0001核准）", "备注说明": "",
        })
        entry, message = self.research.run_action(self.topic_b["id"], "结题归档")
        self.assertIsNone(entry)
        self.assertIn("结题校验未通过", message)
        self.assertIn("越权提交", message)
        dirty = self.citation_row("CIT-DIRTY")
        self.assertEqual(dirty["status"], "待补授权")
        # 课题未被误结题
        self.assertNotEqual(self.topic_b["status"], "已结题")

    # ---------- 3. 主场景：结题办理中收回第 4 页 ----------

    def test_revoke_page_during_closure_then_verify(self):
        # 甲组办理 1-4 页正式引用
        citation, errors = self.create_citation("CIT-A3", TOPIC_A, GROUP_A, "1-4", CRED_A)
        self.assertEqual(errors, [])
        # 甲组提交结题，回执尚未返回（结题办理中）
        _, message = self.research.run_action(self.topic_a["id"], "提交结题")
        self.assertEqual(self.topic_a["status"], "结题办理中")
        # 档案员发现页码授权有误，收回第 4 页 —— 与结题办理冲突
        credential = self.credential_row()
        _, message = self.credentials.run_action(credential["id"], "收回页码", remark="4")
        self.assertIn("结题办理中", message)
        self.assertIn(TOPIC_A, message)
        self.assertEqual(self.credential_row()["已收回页码"], "4")
        self.assertEqual(self.credentials.effective_pages(self.credential_row()), {1, 2, 3})
        # 涉及第 4 页的引用转待补授权；只引 1-3 的种子引用不受影响
        self.assertEqual(self.citation_row("CIT-A3")["status"], "待补授权")
        self.assertEqual(self.citation_row("CIT-0001")["status"], "已引用")
        # 需补授权的结果回写档案待办
        todos = self.archives.archive_todos(ARCHIVE_NO)
        self.assertEqual(len(todos), 1)
        self.assertIn("CIT-A3", todos[0]["说明"])
        self.assertIn("需补授权", todos[0]["说明"])
        # 结题被拦下：不能出现已结题却把未获准页签成允许的回执
        entry, message = self.research.run_action(self.topic_a["id"], "结题归档")
        self.assertIsNone(entry)
        self.assertIn("结题校验未通过", message)
        self.assertEqual(self.topic_a["status"], "结题办理中")
        self.assertNotIn("结题回执", self.topic_a)
        # 乙组尝试引用同页（第 4 页）：甲组凭据 → 越权；乙组自己凭据 5-8 → 不含第 4 页
        entry, errors = self.create_citation("CIT-B2", TOPIC_B, GROUP_B, "4", CRED_A)
        self.assertIsNone(entry)
        self.assertIn("越权提交", errors[0])
        cred_b = self.credentials.find_by_no(CRED_B)
        _, message = self.credentials.run_action(cred_b["id"], "核准凭据")
        self.assertEqual(self.credentials.find_by_no(CRED_B)["status"], "已核准")
        entry, errors = self.create_citation("CIT-B3", TOPIC_B, GROUP_B, "4", CRED_B)
        self.assertIsNone(entry)
        self.assertIn("超出凭据当前有效范围", errors[0])
        # 实际可办：乙组在自己范围内（5-8）可以办理
        entry, errors = self.create_citation("CIT-B4", TOPIC_B, GROUP_B, "5-6", CRED_B)
        self.assertEqual(errors, [])
        self.assertEqual(entry["status"], "已引用")
        # 历史证据：收回不影响当时核准快照
        self.assertEqual(self.citation_row("CIT-A3")["核准快照"],
                         "ARCH-0007第1-4页（凭据RC-2026-0001核准）")
        # 档案员核实后恢复第 4 页，课题组办理补授权核验
        _, message = self.credentials.run_action(credential["id"], "恢复页码", remark="4")
        self.assertEqual(self.credentials.effective_pages(self.credential_row()), {1, 2, 3, 4})
        _, message = self.citations.run_action(self.citation_row("CIT-A3")["id"], "补授权核验")
        self.assertEqual(self.citation_row("CIT-A3")["status"], "已引用")
        # 结题放行，回执只含当下核验通过的引用
        entry, message = self.research.run_action(self.topic_a["id"], "结题归档")
        self.assertIsNotNone(entry)
        self.assertEqual(self.topic_a["status"], "已结题")
        receipt = self.topic_a["结题回执"]
        self.assertEqual({item["引用编号"] for item in receipt}, {"CIT-A3", "CIT-0001"})
        for item in receipt:
            self.assertEqual(item["档案编号"], ARCHIVE_NO)
        # 归档责任核算：只算甲组实际结题的引用，不把乙组误算进去
        records = self.archives.closure_records(ARCHIVE_NO)
        self.assertEqual(records["结题引用总数"], 2)
        self.assertEqual(len(records["课题组核算"]), 1)
        self.assertEqual(records["课题组核算"][0]["课题组"], GROUP_A)
        self.assertEqual(records["课题组核算"][0]["结题引用数"], 2)

    # ---------- 4. 已结题回执不含未获准页 ----------

    def test_closure_receipt_excludes_unauthorized_pages(self):
        citation, _ = self.create_citation("CIT-A4", TOPIC_A, GROUP_A, "1-4", CRED_A)
        self.research.run_action(self.topic_a["id"], "提交结题")
        credential = self.credential_row()
        self.credentials.run_action(credential["id"], "收回页码", remark="4")
        # 课题组撤回含第 4 页的引用，改办 1-3 页
        self.citations.run_action(citation["id"], "退回引用")
        new_citation, errors = self.create_citation("CIT-A5", TOPIC_A, GROUP_A, "1-3", CRED_A)
        self.assertEqual(errors, [])
        entry, message = self.research.run_action(self.topic_a["id"], "结题归档")
        self.assertIsNotNone(entry, message)
        receipt = self.topic_a["结题回执"]
        pages_in_receipt = set()
        for item in receipt:
            pages_in_receipt |= parse_pages(item["引用页码"])
        self.assertNotIn(4, pages_in_receipt)  # 回执里没有把未获准的第 4 页签成允许
        self.assertEqual(pages_in_receipt, {1, 2, 3})

    # ---------- 5. 历史可回查，新访问按当下资格 ----------

    def test_history_kept_while_new_access_checked_on_current(self):
        citation, _ = self.create_citation("CIT-A6", TOPIC_A, GROUP_A, "1-4", CRED_A)
        self.research.run_action(self.topic_a["id"], "提交结题")
        entry, message = self.research.run_action(self.topic_a["id"], "结题归档")
        self.assertIsNotNone(entry, message)
        # 结题后凭据整体收回：已办结的回执与快照不变（历史证据）
        credential = self.credential_row()
        _, message = self.credentials.run_action(credential["id"], "收回凭据")
        self.assertEqual(self.credential_row()["status"], "已收回")
        self.assertEqual(self.citation_row("CIT-A6")["status"], "已结题")
        self.assertEqual(self.citation_row("CIT-A6")["核准快照"],
                         "ARCH-0007第1-4页（凭据RC-2026-0001核准）")
        receipt = self.topic_a["结题回执"]
        self.assertTrue(any(item["引用编号"] == "CIT-A6" and item["引用页码"] == "1-4"
                            for item in receipt))
        # 新的访问按当下资格校验：凭据已收回，同页引用办不下来
        entry, errors = self.create_citation("CIT-A7", TOPIC_A, GROUP_A, "1-2", CRED_A)
        self.assertIsNone(entry)
        self.assertIn("已收回", errors[0])

    # ---------- 6. 凭据整体收回级联 ----------

    def test_full_revocation_cascades_to_archive_todo(self):
        citation, _ = self.create_citation("CIT-A8", TOPIC_A, GROUP_A, "2-3", CRED_A)
        credential = self.credential_row()
        _, message = self.credentials.run_action(credential["id"], "收回凭据")
        self.assertIn("待补授权", message)
        self.assertEqual(self.citation_row("CIT-A8")["status"], "待补授权")
        self.assertEqual(self.citation_row("CIT-0001")["status"], "待补授权")
        todos = self.archives.archive_todos(ARCHIVE_NO)
        self.assertEqual(len(todos), 2)
        archive = self.archives.find_by_no(ARCHIVE_NO)
        self.assertTrue(archive["pending"])
        # 档案员办结待办
        _, message = self.archives.run_action(archive["id"], "办结待办")
        self.assertIn("2项", message)
        self.assertEqual(self.archives.archive_todos(ARCHIVE_NO), [])


if __name__ == "__main__":
    unittest.main()
