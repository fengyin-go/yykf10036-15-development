"""跨模块协作路由：提供跨业务模块的数据流查询与触发API。"""
from __future__ import annotations
from typing import Any

from fastapi import APIRouter, HTTPException
from app.services import SERVICES, service_for

router = APIRouter(prefix="/api/cross", tags=["跨模块协作"])


@router.get("/summary")
def cross_module_summary() -> dict[str, Any]:
    """获取所有模块的跨模块联动状态摘要。"""
    modules = []
    for key, svc in SERVICES.items():
        snapshot = svc.domain_snapshot()
        modules.append({"module": key, "entity": snapshot["entity"], "count": snapshot["count"],
                        "by_status": snapshot["by_status"], "abnormal": snapshot["abnormal"]})
    # disease → plan 关联
    eval_svc = service_for("condition_eval")
    plan_svc = service_for("restoration_plan")
    rt_svc = service_for("risk_control")
    mat_svc = service_for("material")

    confirmed_evals = eval_svc.get_confirmed_evals() if eval_svc and hasattr(eval_svc,'get_confirmed_evals') else []
    approved_plans = plan_svc.get_approved_plans() if plan_svc and hasattr(plan_svc,'get_approved_plans') else []
    low_stock = mat_svc.check_low_stock() if mat_svc and hasattr(mat_svc,'check_low_stock') else []
    active_risks = rt_svc.active_risks() if rt_svc and hasattr(rt_svc,'active_risks') else []

    return {"modules": modules,
            "cross_links": [{"from": "condition_eval", "to": "restoration_plan", "count": len(confirmed_evals),
                            "desc": "已确认评估可供生成方案"},
                           {"from": "restoration_plan", "to": "treatment", "count": len(approved_plans),
                            "desc": "已批准方案待修复实施"},
                           {"from": "restoration_plan", "to": "material", "count": len(approved_plans),
                            "desc": "已批准方案需材料领用"},
                           {"from": "environment", "to": "risk_control", "count": len(active_risks),
                            "desc": "环境监测异常触发风险"}],
            "alerts": [{"type": "low_stock", "count": len(low_stock),
                        "message": f"{len(low_stock)}种材料储量不足" if low_stock else "材料储量正常"},
                       {"type": "active_risks", "count": len(active_risks),
                        "message": f"{len(active_risks)}项活跃风险待处理" if active_risks else "无活跃风险"}]}


@router.get("/eval-to-plan/{relic_name}")
def eval_to_plan(relic_name: str) -> dict[str, Any]:
    """病害评估→修复方案数据流：查询特定文物的评估与方案关联。"""
    eval_svc = service_for("condition_eval")
    plan_svc = service_for("restoration_plan")
    if not eval_svc or not plan_svc:
        raise HTTPException(404, "必需模块不存在")
    evals = eval_svc.get_evals_by_relic(relic_name) if hasattr(eval_svc,'get_evals_by_relic') else []
    plans = plan_svc.get_plans_by_relic(relic_name) if hasattr(plan_svc,'get_plans_by_relic') else []
    return {"relic": relic_name, "evals": evals, "plans": plans,
            "has_confirmed_eval": any(e.get("status")=="已确认" for e in evals),
            "has_approved_plan": any(p.get("status")=="已批准" for p in plans)}


@router.get("/plan-to-material/{relic_name}")
def plan_to_material(relic_name: str) -> dict[str, Any]:
    """修复方案→材料领用数据流：查询方案和关联材料。"""
    plan_svc = service_for("restoration_plan")
    if not plan_svc or not hasattr(plan_svc, 'suggest_material_requisition'):
        raise HTTPException(404, "必需模块不存在或方法未实现")
    result = plan_svc.suggest_material_requisition(relic_name)
    return result


@router.get("/treatment-validation/{entry_id}")
def treatment_validation(entry_id: int) -> dict[str, Any]:
    """修复实施→材料消耗校验：验收前检查材料储量。"""
    svc = service_for("treatment")
    if not svc or not hasattr(svc, 'validate_materials_available'):
        raise HTTPException(404, "治疗服务不存在或方法未实现")
    result = svc.validate_materials_available(entry_id)
    return result


@router.get("/env-to-risk")
def env_to_risk() -> dict[str, Any]:
    """环境监测→风险防控：环境异常自动触发风险风险记录。"""
    rt_svc = service_for("risk_control")
    if not rt_svc or not hasattr(rt_svc, 'trigger_from_environment'):
        raise HTTPException(404, "必需模块不存在或方法未实现")
    result = rt_svc.trigger_from_environment()
    return result


@router.get("/cross-risks")
def cross_risks() -> dict[str, Any]:
    """多模块风险综合扫描。"""
    rt_svc = service_for("risk_control")
    if not rt_svc or not hasattr(rt_svc, 'check_cross_module_risks'):
        raise HTTPException(404, "风险模块不存在或方法未实现")
    result = rt_svc.check_cross_module_risks()
    return result


@router.get("/exhibition-transport/{exhibit_id}")
def exhibition_transport(exhibit_id: int) -> dict[str, Any]:
    """展出管理→运输记录校验。"""
    svc = service_for("exhibition")
    if not svc or not hasattr(svc, 'check_transport_ready'):
        raise HTTPException(404, "必需模块不存在或方法未实现")
    result = svc.check_transport_ready(exhibit_id)
    return result


@router.get("/loan-insurance/{relic_name}")
def loan_insurance(relic_name: str) -> dict[str, Any]:
    """借展管理→保险状态校验。"""
    svc = service_for("loan_manage")
    if not svc or not hasattr(svc, 'check_insurance_active'):
        raise HTTPException(404, "必需模块不存在或方法未实现")
    result = {"relic": relic_name, "insurance_active": svc.check_insurance_active(relic_name)}
    return result


@router.get("/expert-plan-revision/{relic_name}")
def expert_plan_revision(relic_name: str) -> dict[str, Any]:
    """专家会审→修复方案修改建议。"""
    svc = service_for("expert_review")
    if not svc or not hasattr(svc, 'suggest_plan_revision'):
        raise HTTPException(404, "必需模块不存在或方法未实现")
    result = svc.suggest_plan_revision(relic_name)
    return result


@router.get("/credential-scope/{credential_no}")
def credential_scope(credential_no: str) -> dict[str, Any]:
    """研究调阅凭据→当前有效范围：新的访问一律按当下资格校验。"""
    svc = service_for("research_credential")
    if not svc or not hasattr(svc, 'find_by_no'):
        raise HTTPException(404, "凭据模块不存在或方法未实现")
    credential = svc.find_by_no(credential_no)
    if credential is None:
        raise HTTPException(404, f"调阅凭据{credential_no}不存在")
    return svc.scope_snapshot(credential)


@router.get("/closure-receipt/{research_id}")
def closure_receipt(research_id: int) -> dict[str, Any]:
    """研究结题→回执回查：已办结课题当时批准的档案编号及页码（历史证据）。"""
    research_svc = service_for("research")
    citation_svc = service_for("archive_citation")
    if not research_svc or not citation_svc:
        raise HTTPException(404, "必需模块不存在")
    research = research_svc.get_entry(research_id)
    if research is None:
        raise HTTPException(404, f"研究课题 {research_id} 不存在")
    citations = [
        {"引用编号": row.get("引用编号"), "档案编号": row.get("档案编号"),
         "引用页码": row.get("引用页码"), "凭据编号": row.get("凭据编号"),
         "核准快照": row.get("核准快照"), "引用状态": row.get("status")}
        for row in citation_svc.citations_of(str(research.get("研究课题", "")))
    ]
    return {"研究课题": research.get("研究课题"), "课题组": research.get("课题组"),
            "课题状态": research.get("status"), "结题回执": research.get("结题回执", []),
            "引用记录": citations}


@router.get("/archive-todos/{archive_no}")
def archive_todos(archive_no: str) -> dict[str, Any]:
    """档案待办：凭据收回后回写的补授权需求。"""
    svc = service_for("archive_doc")
    if not svc or not hasattr(svc, 'archive_todos'):
        raise HTTPException(404, "档案模块不存在或方法未实现")
    archive = svc.find_by_no(archive_no)
    if archive is None:
        raise HTTPException(404, f"档案{archive_no}不存在")
    return {"档案编号": archive_no, "待办事项": svc.archive_todos(archive_no)}


@router.get("/archive-closures/{archive_no}")
def archive_closures(archive_no: str) -> dict[str, Any]:
    """档案归档责任核算：按课题组归集实际结题办理记录，不把其他组误算进去。"""
    svc = service_for("archive_doc")
    if not svc or not hasattr(svc, 'closure_records'):
        raise HTTPException(404, "档案模块不存在或方法未实现")
    archive = svc.find_by_no(archive_no)
    if archive is None:
        raise HTTPException(404, f"档案{archive_no}不存在")
    return svc.closure_records(archive_no)