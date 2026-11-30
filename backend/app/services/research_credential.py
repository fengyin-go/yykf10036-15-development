"""research_credential领域服务：研究调阅凭据。

凭据是按课题组签发的受控调阅许可，指明获准打开的档案编号、页码范围和用途。
研究记录办理正式引用时必须出示有效凭据；凭据可整体收回，也可按页收回，
收回后受影响的引用转入待补授权并回写档案待办。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pages import format_pages, parse_pages
from app.store import store

# 档案处于这些状态时才允许核准调阅凭据
ARCHIVABLE_STATUS = ("已归档", "已调阅")


class ResearchCredentialService(BaseModuleService):
    MODULE = "research_credential"
    ENTITY = "调阅凭据"
    OPERATION_TERM = "核准凭据"
    LIST_FIELDS = ["凭据编号", "课题组", "关联档案", "获准页码", "调阅用途",
                   "签发日期", "已收回页码", "备注说明"]
    REQUIRED_FIELDS = ["凭据编号", "课题组", "关联档案", "获准页码", "调阅用途"]
    STATUS_ORDER = ["草稿", "待核准", "已核准", "已收回"]
    ACTION_RULES = {"核准凭据": "已核准", "退回申请": "草稿", "收回凭据": "已收回"}
    NEGATIVE_ACTIONS = ["收回凭据", "收回页码"]
    PAGE_ACTIONS = ("收回页码", "恢复页码")

    # ---------- 查询 ----------

    def find_by_no(self, credential_no: str) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if row.get("凭据编号") == credential_no:
                return row
        return None

    def effective_pages(self, row: dict[str, Any]) -> set[int]:
        """凭据当前有效页码：已收回的凭据没有任何有效页，否则扣除已收回页码。"""
        if row.get("status") == "已收回":
            return set()
        granted = parse_pages(row.get("获准页码", ""))
        revoked = parse_pages(row.get("已收回页码", ""))
        return granted - revoked

    def scope_snapshot(self, row: dict[str, Any]) -> dict[str, Any]:
        """凭据当前资格快照，供跨模块查询与前端展示。"""
        return {
            "凭据编号": row.get("凭据编号"),
            "课题组": row.get("课题组"),
            "关联档案": row.get("关联档案"),
            "凭据状态": row.get("status"),
            "获准页码": row.get("获准页码"),
            "已收回页码": row.get("已收回页码") or "",
            "当前有效页码": format_pages(self.effective_pages(row)),
        }

    # ---------- 登记 ----------

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if errors:
            return None, errors
        try:
            if not parse_pages(entry.get("获准页码", "")):
                errors.append("获准页码不能为空或格式有误（示例：1-4 或 1,3,5-7）")
        except ValueError:
            errors.append("获准页码格式有误（示例：1-4 或 1,3,5-7）")
        archive_no = str(entry.get("关联档案", ""))
        if self._find_archive(archive_no) is None:
            errors.append(f"关联档案「{archive_no}」在档案归档中不存在，请先归档")
        if errors:
            store.rows(self.MODULE).remove(entry)
            return None, errors
        entry["已收回页码"] = str(entry.get("已收回页码") or "")
        return entry, []

    # ---------- 动作 ----------

    def run_action(self, entry_id: int, action: str, remark: str | None = None) -> tuple:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in self.PAGE_ACTIONS:
            return self._run_page_action(entry, action, remark)
        if action == "核准凭据":
            error = self._check_approvable(entry)
            if error:
                return None, error
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        message = f"{self.ENTITY}已{action}"
        if action == "收回凭据":
            affected, conflicts = self._cascade_revoke(entry, None)
            message += (
                f"，{len(affected)}条已引用记录转待补授权并回写档案待办"
                if affected else "，无受影响引用"
            )
            if conflicts:
                message += f"；与结题办理中的课题冲突：{'、'.join(conflicts)}"
        return entry, message

    # ---------- 内部 ----------

    def _find_archive(self, archive_no: str) -> dict[str, Any] | None:
        for row in store.rows("archive_doc"):
            if row.get("档案编号") == archive_no:
                return row
        return None

    def _check_approvable(self, entry: dict[str, Any]) -> str | None:
        archive_no = str(entry.get("关联档案", ""))
        archive = self._find_archive(archive_no)
        if archive is None:
            return f"关联档案「{archive_no}」在档案归档中不存在，请先归档"
        if archive.get("status") not in ARCHIVABLE_STATUS:
            return f"档案「{archive_no}」当前状态为{archive.get('status')}，未归档不能核准调阅"
        try:
            if not parse_pages(entry.get("获准页码", "")):
                return "获准页码不能为空或格式有误（示例：1-4 或 1,3,5-7）"
        except ValueError:
            return "获准页码格式有误（示例：1-4 或 1,3,5-7）"
        return None

    def _run_page_action(self, entry: dict[str, Any], action: str,
                         remark: str | None) -> tuple:
        if entry.get("status") != "已核准":
            return None, f"凭据当前状态为{entry.get('status')}，只有已核准凭据才能{action}"
        try:
            pages = parse_pages(remark or "")
        except ValueError:
            return None, "页码格式有误（示例：4 或 2-3）"
        if not pages:
            return None, f"请在备注中给出要{action}的页码（如 4 或 2-3）"
        revoked = parse_pages(entry.get("已收回页码", ""))
        if action == "收回页码":
            effective = self.effective_pages(entry)
            if not pages <= effective:
                return None, (
                    f"页码{format_pages(pages)}不在当前有效范围"
                    f"「{format_pages(effective) or '空'}」内，无需收回"
                )
            entry["已收回页码"] = format_pages(revoked | pages)
            entry["abnormal"] = True
            affected, conflicts = self._cascade_revoke(entry, pages)
            message = (
                f"已收回第{format_pages(pages)}页调阅权限，当前有效页码："
                f"{format_pages(self.effective_pages(entry)) or '空'}"
            )
            if affected:
                message += f"，{len(affected)}条已引用记录转待补授权并回写档案待办"
            if conflicts:
                message += f"；与结题办理中的课题冲突：{'、'.join(conflicts)}"
            return entry, message
        # 恢复页码
        if not pages <= revoked:
            return None, f"页码{format_pages(pages)}不在已收回页码「{format_pages(revoked) or '空'}」内"
        entry["已收回页码"] = format_pages(revoked - pages)
        if not parse_pages(entry["已收回页码"]):
            entry["abnormal"] = False
        return entry, (
            f"已恢复第{format_pages(pages)}页调阅权限，当前有效页码："
            f"{format_pages(self.effective_pages(entry))}；受影响引用仍需课题组办理补授权核验"
        )

    def _cascade_revoke(self, entry: dict[str, Any],
                        revoked_pages: set[int] | None) -> tuple[list[dict], list[str]]:
        """凭据收回（revoked_pages=None 为整体收回）后，把受影响的已引用记录转待补授权。

        返回 (受影响引用, 结题办理中冲突课题)。
        """
        from app.services import service_for  # 延迟导入，避免服务注册循环依赖

        citation_svc = service_for("archive_citation")
        affected: list[dict] = []
        conflicts: list[str] = []
        for citation in store.rows("archive_citation"):
            if citation.get("凭据编号") != entry.get("凭据编号"):
                continue
            if citation.get("status") != "已引用":
                continue
            cited = parse_pages(citation.get("引用页码", ""))
            if revoked_pages is not None and not (cited & revoked_pages):
                continue
            reason = (
                f"凭据{entry.get('凭据编号')}已整体收回"
                if revoked_pages is None
                else f"凭据{entry.get('凭据编号')}已收回第{format_pages(revoked_pages)}页"
            )
            citation_svc.mark_pending_reauth(citation, reason)
            affected.append(citation)
            research = citation_svc.find_research(citation.get("研究课题", ""))
            if research and research.get("status") == "结题办理中":
                conflicts.append(str(citation.get("研究课题")))
        return affected, conflicts
