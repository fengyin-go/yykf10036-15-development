"""archive_citation领域服务：研究课题对文物档案的受控引用。

办理正式引用时按凭据当下资格校验（凭据有效、组档相符、页码在授权范围内），
并留存核准快照；课题结题时再次校验每条引用，失效引用转待补授权并回写档案待办，
全部通过才生成结题回执。已办结的引用可随时回查当时批准的档案编号及页码。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pages import format_pages, parse_pages
from app.store import store


class ArchiveCitationService(BaseModuleService):
    MODULE = "archive_citation"
    ENTITY = "引用记录"
    OPERATION_TERM = "办理引用"
    LIST_FIELDS = ["引用编号", "研究课题", "课题组", "档案编号", "引用页码",
                   "凭据编号", "核准快照", "备注说明"]
    REQUIRED_FIELDS = ["引用编号", "研究课题", "课题组", "档案编号", "引用页码", "凭据编号"]
    STATUS_ORDER = ["待核验", "已引用", "待补授权", "已结题"]
    ACTION_RULES = {"补授权核验": "已引用", "退回引用": "待核验"}
    NEGATIVE_ACTIONS = ["退回引用"]

    # ---------- 查询 ----------

    def find_research(self, topic: str) -> dict[str, Any] | None:
        for row in store.rows("research"):
            if row.get("研究课题") == topic:
                return row
        return None

    def citations_of(self, topic: str) -> list[dict[str, Any]]:
        return [row for row in store.rows(self.MODULE) if row.get("研究课题") == topic]

    # ---------- 登记（办理正式引用） ----------

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if errors:
            return None, errors
        error = self._check_against_current(entry)
        if error:
            store.rows(self.MODULE).remove(entry)
            return None, [error]
        self._approve(entry)
        return entry, []

    # ---------- 动作 ----------

    def run_action(self, entry_id: int, action: str) -> tuple:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action == "补授权核验":
            if entry.get("status") not in ("待核验", "待补授权"):
                return None, f"引用当前状态为{entry.get('status')}，无需补授权核验"
            error = self._check_against_current(entry)
            if error:
                return None, f"补授权核验未通过：{error}"
            self._approve(entry)
            entry["备注说明"] = "补授权核验通过，恢复正式引用"
            return entry, "引用记录已补授权核验，恢复正式引用"
        # 退回引用
        if entry.get("status") not in ("已引用", "待补授权"):
            return None, f"引用当前状态为{entry.get('status')}，不能退回"
        entry["status"] = target
        entry["pending"] = True
        entry["abnormal"] = True
        return entry, f"{self.ENTITY}已{action}，不再计入结题校验"

    # ---------- 结题校验 ----------

    def validate_closure(self, research: dict[str, Any]) -> tuple[bool, str, list[dict]]:
        """课题结题时校验其全部正式引用。

        返回 (是否通过, 说明, 结题回执)。回执只含结题当下核验通过的引用，
        失效引用转待补授权并回写档案待办，结题被拦下。
        """
        topic = str(research.get("研究课题", ""))
        problems: list[str] = []
        receipt: list[dict] = []
        active: list[dict] = []
        for citation in self.citations_of(topic):
            if citation.get("status") in ("待核验", "已结题"):
                continue  # 未正式引用或已办结的，不参与本次结题
            error = self._check_against_current(citation, research)
            if error:
                self.mark_pending_reauth(citation, f"结题校验未通过：{error}")
                problems.append(f"引用{citation.get('引用编号')}：{error}")
            else:
                active.append(citation)
        if problems:
            return False, "结题校验未通过，已拦下：" + "；".join(problems), []
        for citation in active:
            citation["status"] = "已结题"
            citation["pending"] = False
            citation["备注说明"] = "结题核验通过"
            receipt.append({
                "引用编号": citation.get("引用编号"),
                "档案编号": citation.get("档案编号"),
                "引用页码": citation.get("引用页码"),
                "凭据编号": citation.get("凭据编号"),
                "核准快照": citation.get("核准快照"),
            })
        return True, f"结题校验通过，{len(receipt)}条受控引用均有有效凭据", receipt

    # ---------- 失效处理 ----------

    def mark_pending_reauth(self, citation: dict[str, Any], reason: str) -> None:
        """把引用转为待补授权，并把补授权需求回写到档案待办（同一引用不重复回写）。"""
        from app.services import service_for  # 延迟导入，避免服务注册循环依赖

        citation["status"] = "待补授权"
        citation["pending"] = True
        citation["abnormal"] = True
        citation["备注说明"] = reason
        archive_svc = service_for("archive_doc")
        if archive_svc is None or not hasattr(archive_svc, "add_todo"):
            return
        archive_no = str(citation.get("档案编号", ""))
        citation_no = str(citation.get("引用编号", ""))
        existing = archive_svc.archive_todos(archive_no) if hasattr(archive_svc, "archive_todos") else []
        if any(citation_no in str(todo.get("说明", "")) for todo in existing):
            return
        archive_svc.add_todo(
            archive_no,
            "研究调阅凭据",
            f"引用{citation_no}（课题「{citation.get('研究课题')}」/"
            f"{citation.get('课题组')}）需补授权：{reason}",
        )

    # ---------- 内部 ----------

    def _check_against_current(self, citation: dict[str, Any],
                               research: dict[str, Any] | None = None) -> str | None:
        """按当下资格校验引用；research 为空时按引用上的课题名查研究记录。"""
        from app.services import service_for  # 延迟导入，避免服务注册循环依赖

        topic = str(citation.get("研究课题", ""))
        if research is None:
            research = self.find_research(topic)
        if research is None:
            return f"研究课题「{topic}」在研究记录中不存在，引用缺少真实可核的依据"
        group = str(citation.get("课题组", ""))
        if group != str(research.get("课题组", "")):
            return (
                f"引用课题组「{group}」与课题「{topic}」所属组"
                f"「{research.get('课题组')}」不符，属于越权提交"
            )
        credential_svc = service_for("research_credential")
        credential = credential_svc.find_by_no(str(citation.get("凭据编号", "")))
        if credential is None:
            return f"调阅凭据{citation.get('凭据编号')}不存在"
        if credential.get("课题组") != group:
            return (
                f"凭据{credential.get('凭据编号')}签发给「{credential.get('课题组')}」，"
                f"「{group}」持此凭据引用属于越权提交"
            )
        if str(credential.get("关联档案")) != str(citation.get("档案编号")):
            return (
                f"凭据{credential.get('凭据编号')}核准的档案是"
                f"「{credential.get('关联档案')}」，不含{citation.get('档案编号')}"
            )
        if credential.get("status") != "已核准":
            return f"凭据{credential.get('凭据编号')}当前状态为{credential.get('status')}，不能作为引用依据"
        try:
            cited = parse_pages(citation.get("引用页码", ""))
        except ValueError:
            return "引用页码格式有误（示例：1-4 或 1,3）"
        if not cited:
            return "引用页码不能为空"
        effective = credential_svc.effective_pages(credential)
        if not cited <= effective:
            return (
                f"引用页码{format_pages(cited)}超出凭据当前有效范围"
                f"「{format_pages(effective) or '空'}」（获准{credential.get('获准页码')}，"
                f"已收回{credential.get('已收回页码') or '无'}）"
            )
        return None

    def _approve(self, citation: dict[str, Any]) -> None:
        """校验通过后转为正式引用，并留存当时批准的档案编号及页码快照。"""
        from app.services import service_for  # 延迟导入，避免服务注册循环依赖

        credential_svc = service_for("research_credential")
        credential = credential_svc.find_by_no(str(citation.get("凭据编号", "")))
        effective = credential_svc.effective_pages(credential)
        citation["status"] = "已引用"
        citation["pending"] = True
        citation["abnormal"] = False
        citation["核准快照"] = (
            f"{citation.get('档案编号')}第{format_pages(effective)}页"
            f"（凭据{citation.get('凭据编号')}核准）"
        )
        citation["approved_pages"] = sorted(effective)
