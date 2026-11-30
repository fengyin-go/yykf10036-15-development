"""archive_doc领域服务"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store

class ArchiveDocService(BaseModuleService):
    MODULE = "archive_doc"
    ENTITY = "档案"
    OPERATION_TERM = "审核归档"
    LIST_FIELDS = ["档案编号", "档案类型", "关联文物", "编制日期", "保存期限", "归档人员", "档案状态", "备注说明"]
    REQUIRED_FIELDS = ["档案编号", "档案类型", "关联文物"]
    STATUS_ORDER = ["草稿", "待审核", "已归档", "已调阅"]
    ACTION_RULES = {"审核归档": "已归档", "退回补充": "草稿", "办理调阅": "已调阅"}
    NEGATIVE_ACTIONS = []

    def type_breakdown(self) -> dict[str,int]:
        rows = store.rows(self.MODULE)
        bd: dict[str,int] = {}
        for row in rows:
            t = row.get("档案类型","未分类"); bd[t]=bd.get(t,0)+1
        return dict(sorted(bd.items(),key=lambda kv:-kv[1]))

    def get_by_relic(self, relic_name:str) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        return [row for row in rows if row.get("关联文物")==relic_name]

    def check_retention_expired(self) -> list[dict[str,Any]]:
        rows = store.rows(self.MODULE)
        expired = []
        for row in rows:
            if row.get("status")=="已归档":
                expired.append({"id":row["id"],"archive_no":row.get("档案编号"),"retention":str(row.get("保存期限",""))})
        return expired

    # ---------- 受控调阅协作：待办与结题核算 ----------

    def find_by_no(self, archive_no:str) -> dict[str,Any] | None:
        for row in store.rows(self.MODULE):
            if row.get("档案编号")==archive_no:
                return row
        return None

    def add_todo(self, archive_no:str, source:str, note:str) -> dict[str,Any] | None:
        """把需补授权等待办回写到档案上，归档人员据此继续处理。"""
        row = self.find_by_no(archive_no)
        if row is None:
            return None
        todos = row.setdefault("待办事项", [])
        todos.append({"来源": source, "说明": note, "状态": "待办"})
        row["pending"] = True
        return row

    def archive_todos(self, archive_no:str) -> list[dict[str,Any]]:
        row = self.find_by_no(archive_no)
        if row is None:
            return []
        return [todo for todo in row.get("待办事项", []) if todo.get("状态")=="待办"]

    def closure_records(self, archive_no:str) -> dict[str,Any]:
        """按课题组归集本档案的实际结题办理记录，归档责任只算各组自己办结的引用。"""
        groups: dict[str, list[dict[str,Any]]] = {}
        for citation in store.rows("archive_citation"):
            if citation.get("档案编号")!=archive_no or citation.get("status")!="已结题":
                continue
            groups.setdefault(str(citation.get("课题组","")), []).append({
                "引用编号": citation.get("引用编号"),
                "研究课题": citation.get("研究课题"),
                "引用页码": citation.get("引用页码"),
                "凭据编号": citation.get("凭据编号"),
                "核准快照": citation.get("核准快照"),
            })
        return {
            "档案编号": archive_no,
            "课题组核算": [
                {"课题组": group, "结题引用": items, "结题引用数": len(items)}
                for group, items in sorted(groups.items())
            ],
            "结题引用总数": sum(len(items) for items in groups.values()),
        }

    def run_action(self, entry_id:int, action:str) -> tuple:
        entry = store.find(self.MODULE, entry_id)
        if entry is None: return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "办结待办":
            todos = entry.get("待办事项", [])
            open_todos = [todo for todo in todos if todo.get("状态")=="待办"]
            if not open_todos:
                return None, "档案当前没有待办事项"
            for todo in open_todos:
                todo["状态"] = "已办结"
            entry["pending"] = entry.get("status")!=self.STATUS_ORDER[-1]
            return entry, f"档案已办结待办，共处理{len(open_todos)}项"
        if action == "审核归档":
            relic = entry.get("关联文物","")
            reg_rows = store.rows("relic_registry")
            if not any(r.get("文物名称")==relic for r in reg_rows):
                return None, f"关联文物「{relic}」在文物登记中不存在请先登记文物"
        target = self.ACTION_RULES.get(action)
        if target is None: return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"]=target; entry["pending"]=target!=self.STATUS_ORDER[-1]
        entry["abnormal"]=action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
