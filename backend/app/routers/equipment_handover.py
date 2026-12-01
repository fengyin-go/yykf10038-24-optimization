"""装备配备交接 API：套件、交接单、签领、出库回执、巡护出发。

前缀 /api/equipment-handovers。所有业务判断在 EquipmentService 内完成，
这里只做参数收口和响应包装。

路由必须排在通用 resource 路由之前注册，否则 /api/equipment-handovers
会被 /api/{module}/{entry_id} 之类的动态路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import service_for
from app.services.equipment import EquipmentService

router = APIRouter(prefix="/api/equipment-handovers", tags=["装备配备交接"])


def equipment_service() -> EquipmentService:
    service = service_for("equipment")
    assert isinstance(service, EquipmentService)
    return service


class HandoverPayload(BaseModel):
    """装备交接动作的通用载荷：字段按动作取用，未用到的忽略。"""

    action: str
    kit_code: str | None = None
    handover_code: str | None = None
    item_code: str | None = None
    part_key: str | None = None
    new_item_code: str | None = None
    recipient: str | None = None
    operator: str | None = None
    route_code: str | None = None
    shift: str | None = None
    reason: str | None = None
    note: str | None = None
    receipt_code: str | None = None
    idempotency_key: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


def _payload(body: HandoverPayload) -> dict[str, Any]:
    merged = dict(body.payload)
    for key, value in body.model_dump(exclude={"action", "payload"}).items():
        if value is not None:
            merged[key] = value
    return merged


@router.get("")
def list_kits() -> dict[str, Any]:
    """全部套件的当前保管人、实物清单、回执和交接历史。"""
    return {"ok": True, **equipment_service().kits_overview()}


@router.get("/route/{route_code}")
def route_readiness(route_code: str) -> dict[str, Any]:
    """巡护路线出发前核对：凭套件出库回执判断是否实际齐装。"""
    result = equipment_service().route_status(route_code)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message"))
    return result


@router.get("/departures")
def list_departures() -> dict[str, Any]:
    """已确认的巡护出发记录。"""
    return {"ok": True, "departures": equipment_service().departures()}


@router.get("/{handover_code}")
def handover_detail(handover_code: str) -> dict[str, Any]:
    """重新进入配备记录：每件实物已交给谁、原套件编号、完整签领流水。"""
    detail = equipment_service().handover_detail(handover_code)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"交接单 {handover_code} 不存在")
    return {"ok": True, "handover": detail}


@router.post("/actions")
def run_handover_action(body: HandoverPayload) -> dict[str, Any]:
    """装备交接动作入口：登记交接、签领实物、补件换件、停用、归还、同步、出发。"""
    result = equipment_service().run_domain_action(body.action, _payload(body))
    result.setdefault("ok", False)
    return result
