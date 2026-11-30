"""research领域服务"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store

class ResearchService(BaseModuleService):
    MODULE = "research"
    ENTITY = "研究课题"
    OPERATION_TERM = "审核立项"
    LIST_FIELDS = ["研究课题", "研究文物", "研究人员", "课题组", "研究方法", "起止日期", "发表情况", "研究状态", "备注说明"]
    REQUIRED_FIELDS = ["研究课题", "研究文物", "研究人员", "课题组"]
    STATUS_ORDER = ["草稿", "待审核", "已立项", "结题办理中", "已结题"]
    ACTION_RULES = {"审核立项": "已立项", "退回修改": "草稿", "提交结题": "结题办理中", "结题归档": "已结题"}
    NEGATIVE_ACTIONS = []

    def get_by_relic(self, relic_name:str) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if row.get("研究文物")==relic_name]

    def published_ratio(self) -> dict[str,Any]:
        rows = store.rows(self.MODULE)
        total = len(rows)
        published = sum(1 for row in rows if row.get("发表情况") and row.get("发表情况")!="未发表")
        return {"total":total,"published":published,"ratio":round(published/total*100,1) if total else 0}

    def method_usage(self) -> dict[str,int]:
        rows = store.rows(self.MODULE)
        u: dict[str,int] = {}
        for row in rows:
            m = row.get("研究方法","未标注"); u[m]=u.get(m,0)+1
        return dict(sorted(u.items(),key=lambda kv:-kv[1]))

    def run_action(self, entry_id:int, action:str) -> tuple:
        entry = store.find(self.MODULE, entry_id)
        if entry is None: return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        closure_note = ""
        if action == "提交结题":
            if entry.get("status") != "已立项":
                return None, f"课题当前状态为{entry.get('status')}，只有已立项课题才能提交结题"
        if action == "结题归档":
            if entry.get("发表情况") and entry.get("发表情况")=="未发表":
                return None, "课题发表情况未填写完整请先填写发表信息后再结题"
            ok, closure_note = self._validate_controlled_citations(entry)
            if not ok:
                return None, closure_note
        target = self.ACTION_RULES.get(action)
        if target is None: return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"]=target; entry["pending"]=target!=self.STATUS_ORDER[-1]
        entry["abnormal"]=action in self.NEGATIVE_ACTIONS
        message = f"{self.ENTITY}已{action}"
        if closure_note:
            message += f"，{closure_note}"
        return entry, message

    def _validate_controlled_citations(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """结题前检验本课题的受控引用：全部有有效凭据才放行，回执留存当时批准的档案编号及页码。"""
        from app.services import service_for  # 延迟导入，避免服务注册循环依赖
        citation_svc = service_for("archive_citation")
        ok, message, receipt = citation_svc.validate_closure(entry)
        if ok:
            entry["结题回执"] = receipt
        return ok, message
