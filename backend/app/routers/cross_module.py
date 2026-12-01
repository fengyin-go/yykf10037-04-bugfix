"""跨模块协同路由：发布凭据、场所准备结果、灾害影响链、物资储量检查。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult
from app.services import publication
from app.services.orchestrator import (
    check_material_stock,
    get_event_impact,
)
from app.store import store

router = APIRouter(prefix="/api/cross-module", tags=["跨模块协同"])


@router.get("/publications")
def list_publications() -> dict:
    """预警发布凭据总览：核对同一预警是否只有一份有效凭据。"""
    return {"items": publication.publication_overview(), "total": len(store.credentials())}


@router.get("/warning-publication/{warning_id}")
def read_warning_publication(warning_id: int) -> dict:
    """按预警取回发布凭据，确认接收中断后用它找回已完成的结果。"""
    warning = store.find("warning", warning_id)
    if warning is None:
        raise HTTPException(status_code=404, detail=f"预警 {warning_id} 不存在或已归档")
    credential = publication.find_credential(warning_id)
    if credential is None:
        return {
            "warning_id": warning_id,
            "预警编号": warning.get("预警编号"),
            "预警状态": warning.get("status"),
            "has_credential": False,
            "message": "该预警尚未确认接收，尚无发布凭据",
        }
    return {
        "warning_id": warning_id,
        "预警编号": warning.get("预警编号"),
        "预警状态": warning.get("status"),
        "has_credential": True,
        "credential": credential,
        "准备结果": [
            item for item in publication.shelter_readiness()
            if item.get("发布凭据编号") == credential.get("凭据编号")
            or item.get("等待预警编号") == warning.get("预警编号")
        ],
    }


@router.get("/shelter-readiness")
def read_shelter_readiness() -> dict:
    """各避难场所的真实准备结果：等的是哪条预警、凭据是否有效、能否办理启用。"""
    items = publication.shelter_readiness()
    return {
        "items": items,
        "total": len(items),
        "pending": sum(1 for item in items if item["当前状态"] == "待准备"),
        "activated": sum(1 for item in items if item["当前状态"] == "已启用"),
    }


@router.get("/shelter-readiness/{shelter_id}")
def read_shelter_readiness_one(shelter_id: int) -> dict:
    for item in publication.shelter_readiness():
        if item["id"] == shelter_id:
            return item
    raise HTTPException(status_code=404, detail=f"场所 {shelter_id} 不存在或已归档")


@router.post("/simulate-receipt-loss")
def simulate_receipt_loss(times: int = Query(default=1, ge=1, le=5)) -> ActionResult:
    """演练用：让接下来 N 次预警确认接收在受理后丢失回包。

    业务状态与凭据已经落库，页面会收到中断提示；按原预警重试即可找回凭据。
    """
    publication.simulate_receipt_loss(times)
    return ActionResult(
        ok=True,
        message=f"已模拟 {times} 次确认接收回执丢失，业务受理仍会完成",
    )


@router.get("/event-impact/{event_id}")
def read_event_impact(event_id: int) -> dict:
    """查询灾害事件对所有关联模块的影响。

    返回该灾害事件在队伍调度、物资调配、搜救跟踪、
    损失评估、恢复重建、避难场所等所有模块中的关联记录。
    """
    result = get_event_impact(event_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/stock-check")
def read_stock_check(
    material_name: str = Query(..., description="物资名称"),
    quantity: int = Query(..., ge=0, description="需求数量"),
) -> dict:
    """检查物资储备站储量是否满足调配需求。

    物资调配消费物资储备数据：汇总所有已启用储备站中
    匹配物资的储量总量，判断是否满足调配需求。
    """
    return check_material_stock(material_name, quantity)
