"""装备管理领域服务：在通用审批配备之外，补上成套装备的交接与出库链路。

一条完整链路：

    套件 KIT → 交接单 H → 逐件签领（只追加流水）→ 套件出库回执 OUT
      → 巡护出发确认（必须凭完整回执）→ 接班同步 / 补件 / 归还

关键约束（都在本文件里判断，路由层不做业务判断）：

- 同一套件同一时间只允许一笔有效出库；并发签领由锁 + 二次校验保证。
- 签领流水只追加不删除；换件会新增一条签领并记录被换下的实物。
- 缺任一部件的套件不能确认巡护出发。
- 断线重试携带同一幂等令牌时，返回原来那笔出库回执，不重复出库。
"""
from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

KITS = "equipment_kits"
ITEMS = "equipment_items"
HANDOVERS = "equipment_handovers"
SIGNOFFS = "equipment_signoffs"
RECEIPTS = "equipment_receipts"
DEPARTURES = "equipment_departures"
TOKENS = "equipment_tokens"

_LOCK = threading.RLock()

# 已签领 / 仍可发放 / 不可发放 的实物状态口径
_ISSUABLE = {"在库", "待签领"}
_HOLDING = {"已签领"}
_UNUSABLE = {"已停用", "维修中", "报废", "已换下", "已归还"}
# 交接单结束态：出库中的“已完成”不算结束，归还后才释放套件。
_CLOSED_HANDOVER = {"已归还", "已取消", "已阻塞"}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


class EquipmentService(BaseModuleService):
    MODULE = "equipment"
    ENTITY = "装备"
    OPERATION_TERM = "审批配备"
    LIST_FIELDS = ["装备名称", "型号规格", "配备人员", "领用日期", "归还日期", "维护周期", "装备状态", "备注说明"]
    REQUIRED_FIELDS = ["装备名称", "型号规格", "配备人员"]
    STATUS_ORDER = ["草稿", "待审批", "已配备", "已报废"]
    ACTION_RULES = {"审批配备": "已配备", "维修送检": "草稿", "报废处理": "已报废"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 通用模块接口：列表 / 详情 / 登记 / 动作
    # ------------------------------------------------------------------
    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self._decorate_equipment(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is None:
            return None
        return self._decorate_equipment(entry, with_kits=True)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing
        kit_code = str(values.get("kit_code") or values.get("型号规格") or "").strip()
        if kit_code.upper().startswith("KIT-"):
            entry["kit_code"] = kit_code
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        kit_code = str(entry.get("kit_code") or "").strip()
        # 套件装备的审批配备必须真的把实物交接出去，不能只改状态。
        if action == "审批配备" and kit_code:
            return self._approve_kit(entry, kit_code)
        if action == "维修送检" and kit_code:
            return self._send_kit_for_repair(entry, kit_code)
        if action == "报废处理" and kit_code:
            return self._scrap_kit(entry, kit_code)
        return super().run_action(entry_id, action)

    # ------------------------------------------------------------------
    # 装备行装饰：让列表直接看见套件当前保管人和回执
    # ------------------------------------------------------------------
    def _decorate_equipment(self, row: dict[str, Any], *, with_kits: bool = False) -> dict[str, Any]:
        data = deepcopy(row)
        kit_code = str(data.get("kit_code") or "").strip()
        if not kit_code:
            return data
        kit = self._kit(kit_code)
        if kit is None:
            return data
        data["装备状态"] = kit.get("status") or data.get("装备状态")
        summary = self._kit_custody_summary(kit)
        data["当前保管人"] = summary["custodian"]
        data["套件编号"] = kit_code
        data["已签领部件"] = summary["signed_label"]
        data["出库回执"] = summary["receipt_code"] or "—"
        if with_kits:
            data["套件"] = self._kit_detail(kit)
        return data

    def _approve_kit(self, entry: dict[str, Any], kit_code: str) -> tuple[dict[str, Any], str]:
        kit = self._kit(kit_code)
        if kit is None:
            return entry, f"套件 {kit_code} 未登记实物清单，无法审批配备"
        with _LOCK:
            handovers = self._kit_handovers(kit_code)
            active = [h for h in handovers if h.get("receipt_code") and h.get("status") not in _CLOSED_HANDOVER]
            if active:
                entry["status"] = "已配备"
                entry["pending"] = False
                entry["装备状态"] = kit.get("status")
                return entry, (
                    f"套件 {kit_code} 已有有效出库回执 {active[0]['receipt_code']}，"
                    f"本次审批不重复出库"
                )
            pending = [h for h in handovers if h.get("status") == "待交接"]
            if len(pending) > 1:
                # 同一套件有两份待交接时，只保留最早一份，其余标记阻塞但不删除。
                pending.sort(key=lambda h: str(h.get("created_at")))
                for duplicate in pending[1:]:
                    duplicate["status"] = "已阻塞"
                    duplicate["blocked_reason"] = (
                        f"同一套件已有待交接单 {pending[0]['handover_code']}，只允许一笔有效出库"
                    )
                entry["装备状态"] = "待交接（已合并重复领用）"
                return entry, (
                    f"套件 {kit_code} 存在 {len(pending)} 份待交接领用，"
                    f"已保留 {pending[0]['handover_code']}，其余标记为已阻塞"
                )
            if not pending:
                entry["status"] = "已配备"
                entry["pending"] = False
                entry["装备状态"] = kit.get("status")
                return entry, f"套件 {kit_code} 当前无待交接领用，已按库存状态配备"
            handover = pending[0]
            handover["status"] = "交接中"
            entry["status"] = "已配备"
            entry["pending"] = False
            entry["领用日期"] = handover.get("created_at", _now())[:10]
            entry["配备人员"] = handover.get("recipient") or entry.get("配备人员")
            entry["装备状态"] = "交接中"
            return entry, f"套件 {kit_code} 已进入交接，交接单 {handover['handover_code']}"

    def _send_kit_for_repair(self, entry: dict[str, Any], kit_code: str) -> tuple[dict[str, Any], str]:
        kit = self._kit(kit_code)
        if kit is None:
            return super().run_action(int(entry["id"]), "维修送检")
        with _LOCK:
            active = [h for h in self._kit_handovers(kit_code)
                      if h.get("receipt_code") and h.get("status") not in _CLOSED_HANDOVER]
            if active:
                return entry, f"套件 {kit_code} 仍在出库中（回执 {active[0]['receipt_code']}），请先办理归还"
            kit["status"] = "维修中"
            entry["status"] = "草稿"
            entry["pending"] = True
            entry["装备状态"] = "维修中"
            return entry, f"套件 {kit_code} 已送检，暂不可出库"

    def _scrap_kit(self, entry: dict[str, Any], kit_code: str) -> tuple[dict[str, Any], str]:
        kit = self._kit(kit_code)
        if kit is None:
            return super().run_action(int(entry["id"]), "报废处理")
        with _LOCK:
            active = [h for h in self._kit_handovers(kit_code)
                      if h.get("receipt_code") and h.get("status") not in _CLOSED_HANDOVER]
            if active:
                return entry, f"套件 {kit_code} 仍有有效出库回执 {active[0]['receipt_code']}，不能报废"
            kit["status"] = "已报废"
            for item in self._kit_items(kit_code):
                if item.get("status") in _ISSUABLE:
                    item["status"] = "报废"
            entry["status"] = "已报废"
            entry["pending"] = False
            entry["装备状态"] = "已报废"
            return entry, f"套件 {kit_code} 已报废"

    # ------------------------------------------------------------------
    # 查询：套件、交接、实物、回执、路线
    # ------------------------------------------------------------------
    def _kit(self, kit_code: str) -> dict[str, Any] | None:
        for kit in store.domain_rows(KITS):
            if kit.get("kit_code") == kit_code:
                return kit
        return None

    def _kit_items(self, kit_code: str) -> list[dict[str, Any]]:
        return [item for item in store.domain_rows(ITEMS) if item.get("kit_code") == kit_code]

    def _item(self, item_code: str) -> dict[str, Any] | None:
        for item in store.domain_rows(ITEMS):
            if item.get("item_code") == item_code:
                return item
        return None

    def _kit_handovers(self, kit_code: str) -> list[dict[str, Any]]:
        rows = [h for h in store.domain_rows(HANDOVERS) if h.get("kit_code") == kit_code]
        return sorted(rows, key=lambda h: str(h.get("created_at")))

    def _handover(self, handover_code: str) -> dict[str, Any] | None:
        for row in store.domain_rows(HANDOVERS):
            if row.get("handover_code") == handover_code:
                return row
        return None

    def _receipt(self, receipt_code: str | None) -> dict[str, Any] | None:
        if not receipt_code:
            return None
        for row in store.domain_rows(RECEIPTS):
            if row.get("receipt_code") == receipt_code:
                return row
        return None

    def _active_handover_of_kit(self, kit_code: str) -> dict[str, Any] | None:
        for handover in self._kit_handovers(kit_code):
            if handover.get("receipt_code") and handover.get("status") not in _CLOSED_HANDOVER:
                return handover
        return None

    def kits_overview(self) -> dict[str, Any]:
        kits = []
        for kit in store.domain_rows(KITS):
            detail = self._kit_detail(kit)
            handovers = [self.handover_detail(h["handover_code"]) for h in self._kit_handovers(kit["kit_code"])]
            receipt = detail["receipt"]
            route = store.find("patrol_route", int(kit.get("patrol_route_id") or 0))
            kits.append({
                **detail,
                "route_name": route.get("路线名称") if route else "",
                "departure_ready": bool(receipt and receipt.get("complete")),
                "handovers": handovers,
                "custody_trail": self.custody_trail(kit["kit_code"]),
            })
        return {"kits": kits, "generated_at": _now()}

    def _kit_detail(self, kit: dict[str, Any]) -> dict[str, Any]:
        data = deepcopy(kit)
        receipt = self._receipt(kit.get("active_receipt_code"))
        handover = self._handover(receipt["handover_code"]) if receipt else None
        data["receipt"] = self._refresh_receipt(receipt, handover) if handover else receipt
        data["items"] = [deepcopy(item) for item in self._kit_items(kit["kit_code"])]
        data["custody"] = self._kit_custody_summary(kit)
        return data

    def _kit_custody_summary(self, kit: dict[str, Any]) -> dict[str, Any]:
        handover = self._active_handover_of_kit(kit["kit_code"])
        items = self._kit_items(kit["kit_code"])
        signed = [item for item in items if item.get("status") == "已签领"]
        if handover is not None:
            holder = handover.get("recipient") or ""
        elif kit.get("status") in {"在库", "维修中", "已报废"}:
            holder = str(kit.get("custodian") or "仓库")
        else:
            signed_holders = {str(item.get("custodian")) for item in signed if item.get("custodian")}
            holder = "、".join(sorted(signed_holders)) or str(kit.get("custodian") or "仓库")
        return {
            "custodian": holder,
            "handover_code": handover.get("handover_code") if handover else None,
            "receipt_code": kit.get("active_receipt_code"),
            "signed_label": "、".join(
                f"{item.get('part_name')}({item.get('item_code')})" for item in signed
            ) or "未签领",
        }

    def handover_detail(self, handover_code: str) -> dict[str, Any] | None:
        handover = self._handover(handover_code)
        if handover is None:
            return None
        data = deepcopy(handover)
        receipt = self._receipt(handover.get("receipt_code"))
        # 回执内容以交接单当前签领状态为准，避免读到旧快照。
        data["receipt"] = self._refresh_receipt(receipt, handover) if receipt else None
        data["items"] = [
            deepcopy(item) for item in store.domain_rows(ITEMS)
            if item.get("item_code") in {line["item_code"] for line in handover.get("lines", [])}
        ]
        data["signoffs"] = self.signoff_trail(handover_code)
        data["missing_parts"] = self._missing_required(handover)
        data["departure_ready"] = not data["missing_parts"]
        data["can_depart"] = bool(data["receipt"] and data["receipt"].get("complete"))
        return data

    def signoff_trail(self, handover_code: str) -> list[dict[str, Any]]:
        rows = [row for row in store.domain_rows(SIGNOFFS) if row.get("handover_code") == handover_code]
        return sorted(rows, key=lambda row: int(row.get("id", 0)))

    def custody_trail(self, kit_code: str) -> list[dict[str, Any]]:
        """返回套件下所有实物最近一次签领的保管人，以及完整签领流水。"""
        handover_codes = {h["handover_code"] for h in self._kit_handovers(kit_code)}
        trail = [row for row in store.domain_rows(SIGNOFFS) if row.get("handover_code") in handover_codes]
        return sorted(trail, key=lambda row: int(row.get("id", 0)))

    def current_custody(self, kit_code: str) -> list[dict[str, Any]]:
        """每件实物当前交给谁、原套件编号是什么。"""
        result = []
        for item in self._kit_items(kit_code):
            result.append({
                "item_code": item.get("item_code"),
                "part_name": item.get("part_name"),
                "model": item.get("model"),
                "status": item.get("status"),
                "custodian": item.get("custodian") or "仓库",
                "original_kit_code": item.get("original_kit_code") or kit_code,
                "current_handover_code": item.get("current_handover_code"),
            })
        return result

    def route_status(self, route_code: str) -> dict[str, Any]:
        route = self._route(route_code)
        if route is None:
            return {"ok": False, "message": f"巡护路线 {route_code} 不存在"}
        kits = [kit for kit in store.domain_rows(KITS)
                if kit.get("route_code") == route_code or int(kit.get("patrol_route_id") or 0) == int(route["id"])]
        rows = []
        for kit in kits:
            receipt = self._receipt(kit.get("active_receipt_code"))
            handover = self._handover(receipt["handover_code"]) if receipt else None
            rows.append({
                "kit_code": kit["kit_code"],
                "kit_name": kit.get("kit_name"),
                "receipt_code": receipt.get("receipt_code") if receipt else None,
                "complete": bool(receipt and receipt.get("complete")),
                "missing_parts": list(receipt.get("missing_parts", [])) if receipt else
                [part["part_name"] for part in kit.get("parts", []) if part.get("required")],
                "custodian": (handover or receipt or {}).get("recipient") or "仓库",
            })
        return {
            "ok": True,
            "route_code": route_code,
            "route_id": route["id"],
            "route_name": route.get("路线名称"),
            "kits": rows,
            "can_depart": any(row["complete"] for row in rows),
            "message": "至少有一套完整出库回执，可确认出发" if any(row["complete"] for row in rows)
            else "没有完整套件出库回执，不能确认巡护出发",
        }

    def _route(self, route_code: str) -> dict[str, Any] | None:
        for route in store.rows("patrol_route"):
            if str(route.get("id")) == str(route_code) or route.get("路线名称") == route_code:
                return route
            if route_code == "ROUTE-A" and route.get("id") == 1:
                return route
            if route_code == "ROUTE-B" and route.get("id") == 2:
                return route
        return None

    def _missing_required(self, handover: dict[str, Any]) -> list[str]:
        missing = []
        for line in handover.get("lines", []):
            if line.get("required") and line.get("line_status") != "已签领":
                missing.append(str(line.get("part_name")))
        return missing

    # ------------------------------------------------------------------
    # 交接单：创建 / 同步 / 取消
    # ------------------------------------------------------------------
    def create_handover(
        self,
        *,
        kit_code: str,
        recipient: str,
        operator: str = "仓管",
        route_code: str | None = None,
        shift: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        with _LOCK:
            cached = self._token_result(idempotency_key, "create")
            if cached is not None:
                return cached
            kit = self._kit(kit_code)
            if kit is None:
                return {"ok": False, "message": f"套件 {kit_code} 不存在"}
            if not str(recipient).strip():
                return {"ok": False, "message": "缺少领用人"}
            if kit.get("status") in {"维修中", "已报废"}:
                return {"ok": False, "message": f"套件 {kit_code} 当前{kit.get('status')}，不可领用"}
            handovers = self._kit_handovers(kit_code)
            duplicate = next(
                (h for h in handovers
                 if h.get("recipient") == recipient and h.get("status") not in _CLOSED_HANDOVER),
                None,
            )
            if duplicate:
                return {
                    "ok": True,
                    "message": f"{recipient} 已有待交接单 {duplicate['handover_code']}，沿用原单",
                    "handover": self.handover_detail(duplicate["handover_code"]),
                    "handover_code": duplicate["handover_code"],
                }
            handover_code = self._next_handover_code()
            lines = []
            for part in kit.get("parts", []):
                item = next(
                    (it for it in self._kit_items(kit_code)
                     if it.get("part_key") == part.get("part_key")
                     and it.get("status") not in {"已换下", "报废", "已停用"}),
                    None,
                )
                lines.append({
                    "part_key": part.get("part_key"),
                    "part_name": part.get("part_name"),
                    "item_code": item.get("item_code") if item else "",
                    "model": item.get("model") if item else part.get("model"),
                    "required": bool(part.get("required")),
                    "line_status": "待签领",
                    "signed_by": "",
                    "signed_at": None,
                    "original_kit_code": kit_code,
                    "replaced_item_code": None,
                })
            handover = {
                "handover_code": handover_code,
                "kit_code": kit_code,
                "recipient": recipient,
                "班次": shift or "当班",
                "operator": operator,
                "route_code": route_code or kit.get("route_code"),
                "status": "待交接",
                "created_at": _now(),
                "updated_at": _now(),
                "receipt_code": None,
                "last_synced_by": None,
                "last_synced_at": None,
                "lines": lines,
            }
            store.domain_rows(HANDOVERS).append(handover)
            self._remember(idempotency_key, "create", handover_code, None)
            return {
                "ok": True,
                "message": f"套件 {kit_code} 已创建交接单 {handover_code}",
                "handover": self.handover_detail(handover_code),
                "handover_code": handover_code,
            }

    def _next_handover_code(self) -> str:
        numbers = []
        for row in store.domain_rows(HANDOVERS):
            code = str(row.get("handover_code", ""))
            try:
                numbers.append(int(code.rsplit("-", 1)[-1]))
            except ValueError:
                continue
        return f"H-2026-{max(numbers, default=100) + 1}"

    def sync_handover(self, handover_code: str, *, operator: str, shift: str | None = None) -> dict[str, Any]:
        """接班同步：把上一班已完成的签领和回执带到当前班次视图。"""
        with _LOCK:
            handover = self._handover(handover_code)
            if handover is None:
                return {"ok": False, "message": f"交接单 {handover_code} 不存在"}
            handover["last_synced_by"] = operator
            handover["last_synced_at"] = _now()
            if shift:
                handover["接班班次"] = shift
            detail = self.handover_detail(handover_code)
            return {
                "ok": True,
                "message": (
                    f"已同步交接单 {handover_code}："
                    f"{len(detail['signoffs'])} 条签领流水，"
                    f"回执 {detail['receipt']['receipt_code'] if detail['receipt'] else '尚未出库'}"
                ),
                "handover": detail,
                "synced_by": operator,
                "synced_at": handover["last_synced_at"],
            }

    def cancel_handover(self, handover_code: str, *, operator: str = "仓管", reason: str = "") -> dict[str, Any]:
        with _LOCK:
            handover = self._handover(handover_code)
            if handover is None:
                return {"ok": False, "message": f"交接单 {handover_code} 不存在"}
            if handover.get("receipt_code") and handover.get("status") not in _CLOSED_HANDOVER:
                return {"ok": False, "message": "交接单已出库，不能直接取消，请先办理归还"}
            handover["status"] = "已取消"
            handover["cancel_reason"] = reason
            handover["updated_at"] = _now()
            return {"ok": True, "message": f"交接单 {handover_code} 已取消", "handover": self.handover_detail(handover_code)}

    # ------------------------------------------------------------------
    # 签领：断线重试、换件、停用、归还
    # ------------------------------------------------------------------
    def sign_item(
        self,
        handover_code: str,
        item_code: str,
        *,
        recipient: str | None = None,
        operator: str = "仓管",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        with _LOCK:
            cached = self._token_result(idempotency_key, "sign")
            if cached is not None:
                return cached
            handover = self._handover(handover_code)
            if handover is None:
                return {"ok": False, "message": f"交接单 {handover_code} 不存在"}
            if handover.get("status") in _CLOSED_HANDOVER:
                return {"ok": False, "message": f"交接单 {handover_code} 当前状态为{handover['status']}，不能继续签领"}
            item = self._item(item_code)
            if item is None:
                return {"ok": False, "message": f"实物 {item_code} 不存在"}
            line = next((row for row in handover["lines"] if row.get("item_code") == item_code), None)
            if line is None:
                return {"ok": False, "message": f"实物 {item_code} 不属于交接单 {handover_code}"}
            if item.get("status") in _UNUSABLE:
                return {
                    "ok": False,
                    "message": f"{item.get('part_name')} {item_code} 当前{item.get('status')}，不能发放",
                    "item": item,
                }
            if item.get("status") == "已签领" and item.get("custodian") not in ("", handover.get("recipient")):
                return {
                    "ok": False,
                    "message": f"{item.get('part_name')} {item_code} 已在 {item.get('current_handover_code')} 交给 {item.get('custodian')}",
                }
            if item.get("status") == "已签领" and line.get("line_status") == "已签领":
                # 同一件重复点击签领：不重复追加流水，直接返回原回执（断线重连兜底）。
                receipt = self._receipt(handover.get("receipt_code"))
                result = {
                    "ok": True,
                    "message": f"{line['part_name']} {item_code} 已在交接单 {handover_code} 签领，沿用原出库回执",
                    "receipt": self._refresh_receipt(receipt, handover) if receipt else None,
                    "receipt_code": handover.get("receipt_code"),
                    "handover": self.handover_detail(handover_code),
                    "already_signed": True,
                    "retry_of": handover_code,
                }
                self._remember(idempotency_key, "sign", handover_code, result)
                return result
            conflict = self._competing_active_handover(handover)
            if conflict is not None:
                blocked = self._block_handover(handover, conflict)
                return {
                    "ok": False,
                    "message": (
                        f"套件 {handover['kit_code']} 已有有效出库 {conflict['receipt_code']}，"
                        f"交接单 {handover_code} 不能重复出库"
                    ),
                    "blocked": blocked,
                }

            signer = recipient or handover.get("recipient")
            item["status"] = "已签领"
            item["custodian"] = signer
            item["current_handover_code"] = handover_code
            line["line_status"] = "已签领"
            line["signed_by"] = signer
            line["signed_at"] = _now()
            handover["updated_at"] = _now()
            self._append_signoff(handover, line, "已签领", signed_by=signer, operator=operator,
                                 note="签领登记")
            receipt = self._ensure_receipt(handover)
            self._refresh_handover_status(handover)
            self._sync_kit_custody(handover, receipt)
            result = {
                "ok": True,
                "message": f"{line['part_name']} {item_code} 已签领给 {signer}",
                "receipt": receipt,
                "receipt_code": receipt["receipt_code"],
                "handover": self.handover_detail(handover_code),
                "retry_of": None,
            }
            self._remember(idempotency_key, "sign", handover_code, result)
            return result

    def replace_part(
        self,
        handover_code: str,
        *,
        part_key: str,
        new_item_code: str,
        operator: str = "仓管",
        note: str = "",
    ) -> dict[str, Any]:
        """补件/换件：旧签领不删除，新增一条换件签领并保留原套件编号。"""
        with _LOCK:
            handover = self._handover(handover_code)
            if handover is None:
                return {"ok": False, "message": f"交接单 {handover_code} 不存在"}
            if handover.get("status") in _CLOSED_HANDOVER:
                return {"ok": False, "message": f"交接单 {handover_code} 已结束，不能补件"}
            line = next((row for row in handover["lines"] if row.get("part_key") == part_key), None)
            if line is None:
                return {"ok": False, "message": f"交接单没有部件 {part_key}"}
            new_item = self._item(new_item_code)
            if new_item is None:
                return {"ok": False, "message": f"实物 {new_item_code} 不存在"}
            if new_item.get("part_key") != part_key:
                return {"ok": False, "message": f"实物 {new_item_code} 不是{line.get('part_name')}，不能补件"}
            if new_item.get("status") in _UNUSABLE:
                return {"ok": False, "message": f"实物 {new_item_code} 当前{new_item.get('status')}，不能补件"}
            if new_item.get("status") == "已签领" and new_item.get("current_handover_code") != handover_code:
                return {"ok": False, "message": f"实物 {new_item_code} 已由其他交接单签领"}
            if part_key == "battery" and not self._battery_compatible(new_item, handover):
                radio = next((row for row in handover["lines"] if row.get("part_key") == "radio"), None)
                return {
                    "ok": False,
                    "message": (
                        f"电池 {new_item_code}（{new_item.get('model')}）与本单对讲机"
                        f"（{self._radio_model(handover)}）不兼容，"
                        f"A班需另找 {radio.get('model') if radio else '同型'} 电池"
                    ),
                }

            old_item_code = line.get("item_code")
            old_item = self._item(old_item_code) if old_item_code else None
            if old_item is not None and old_item.get("status") == "已签领":
                old_item["status"] = "已换下"
                old_item["custodian"] = ""
                self._append_signoff(
                    handover, line, "已换下", signed_by="", operator=operator,
                    note=note or f"换件：{old_item_code} 换下，原签领保留",
                )
            if old_item is not None and old_item.get("status") != "已换下":
                old_item["status"] = "已换下"
                old_item["custodian"] = ""

            new_item["kit_code"] = handover["kit_code"]
            new_item["original_kit_code"] = new_item.get("original_kit_code") or handover["kit_code"]
            new_item["status"] = "待签领"
            new_item["custodian"] = ""
            new_item["current_handover_code"] = handover_code
            line["item_code"] = new_item_code
            line["model"] = new_item.get("model")
            line["line_status"] = "待签领"
            line["signed_by"] = ""
            line["signed_at"] = None
            line["replaced_item_code"] = old_item_code or None
            handover["updated_at"] = _now()
            self._append_signoff(
                handover, line, "换件待签领", signed_by="", operator=operator,
                note=note or f"换件：以 {new_item_code} 替代 {old_item_code}，原套件 {handover['kit_code']}",
            )
            self._refresh_handover_status(handover)
            receipt = self._refresh_receipt(self._receipt(handover.get("receipt_code")), handover)
            self._sync_kit_custody(handover, receipt)
            return {
                "ok": True,
                "message": (
                    f"{line['part_name']} 已换成 {new_item_code}"
                    f"{'（兼容替代）' if part_key == 'battery' else ''}，"
                    f"原签领保留在交接单 {handover_code}"
                ),
                "handover": self.handover_detail(handover_code),
                "receipt": receipt,
            }

    def _battery_compatible(self, battery: dict[str, Any], handover: dict[str, Any]) -> bool:
        radio_model = self._radio_model(handover)
        return bool(radio_model) and battery.get("model") == radio_model

    def _radio_model(self, handover: dict[str, Any]) -> str:
        radio_line = next((row for row in handover.get("lines", []) if row.get("part_key") == "radio"), None)
        radio_item = self._item(radio_line["item_code"]) if radio_line and radio_line.get("item_code") else None
        return str((radio_item or {}).get("model") or (radio_line or {}).get("model") or "")

    def disable_item(self, item_code: str, *, reason: str, operator: str = "仓管") -> dict[str, Any]:
        """维修结果返回时停用实物；已发出的同一套件后续不能再签领该件。"""
        with _LOCK:
            item = self._item(item_code)
            if item is None:
                return {"ok": False, "message": f"实物 {item_code} 不存在"}
            item["status"] = "已停用"
            item["custodian"] = ""
            item["disable_reason"] = reason
            handover = None
            for row in store.domain_rows(HANDOVERS):
                if any(line.get("item_code") == item_code for line in row.get("lines", [])):
                    handover = row
                    line = next(line for line in row["lines"] if line.get("item_code") == item_code)
                    line["line_status"] = "已停用"
                    self._append_signoff(
                        row, line, "已停用", signed_by="", operator=operator,
                        note=reason or "维修结果：停止使用",
                    )
                    self._refresh_handover_status(row)
                    receipt = self._refresh_receipt(self._receipt(row.get("receipt_code")), row)
                    self._sync_kit_custody(row, receipt)
            return {
                "ok": True,
                "message": f"{item.get('part_name')} {item_code} 已停用：{reason}",
                "item": deepcopy(item),
                "handover": self.handover_detail(handover["handover_code"]) if handover else None,
            }

    def return_item(
        self,
        handover_code: str,
        item_code: str,
        *,
        operator: str = "仓管",
        note: str = "",
    ) -> dict[str, Any]:
        with _LOCK:
            handover = self._handover(handover_code)
            if handover is None:
                return {"ok": False, "message": f"交接单 {handover_code} 不存在"}
            item = self._item(item_code)
            line = next((row for row in handover.get("lines", []) if row.get("item_code") == item_code), None)
            if item is None or line is None:
                return {"ok": False, "message": f"实物 {item_code} 不在交接单 {handover_code} 内"}
            if item.get("status") != "已签领":
                return {"ok": False, "message": f"实物 {item_code} 当前不是已签领状态，无法归还"}
            item["status"] = "在库"
            item["custodian"] = "仓库"
            item["current_handover_code"] = None
            line["line_status"] = "已归还"
            line["signed_by"] = ""
            line["signed_at"] = None
            self._append_signoff(handover, line, "已归还", signed_by="", operator=operator,
                                 note=note or "归还仓库")
            self._refresh_handover_status(handover)
            receipt = self._refresh_receipt(self._receipt(handover.get("receipt_code")), handover)
            self._sync_kit_custody(handover, receipt)
            return {
                "ok": True,
                "message": f"{line['part_name']} {item_code} 已归还仓库",
                "handover": self.handover_detail(handover_code),
                "receipt": receipt,
            }

    def _competing_active_handover(self, handover: dict[str, Any]) -> dict[str, Any] | None:
        for other in self._kit_handovers(handover["kit_code"]):
            if other["handover_code"] == handover["handover_code"]:
                continue
            if other.get("receipt_code") and other.get("status") not in _CLOSED_HANDOVER:
                return other
        return None

    def _block_handover(self, handover: dict[str, Any], winner: dict[str, Any]) -> dict[str, Any]:
        handover["status"] = "已阻塞"
        handover["blocked_reason"] = (
            f"同一套件已有有效出库 {winner.get('receipt_code')}（{winner.get('handover_code')}），"
            f"只允许一笔有效出库"
        )
        handover["updated_at"] = _now()
        return deepcopy(handover)

    def _append_signoff(
        self,
        handover: dict[str, Any],
        line: dict[str, Any],
        status: str,
        *,
        signed_by: str,
        operator: str,
        note: str,
    ) -> dict[str, Any]:
        rows = store.domain_rows(SIGNOFFS)
        record = {
            "id": _next_id(rows),
            "handover_code": handover["handover_code"],
            "item_code": line.get("item_code"),
            "part_key": line.get("part_key"),
            "part_name": line.get("part_name"),
            "status": status,
            "recipient": signed_by,
            "班次": handover.get("班次"),
            "operator": operator,
            "signed_at": _now(),
            "original_kit_code": line.get("original_kit_code") or handover.get("kit_code"),
            "replaced_item_code": line.get("replaced_item_code"),
            "note": note,
        }
        rows.append(record)
        return record

    def _ensure_receipt(self, handover: dict[str, Any]) -> dict[str, Any]:
        receipt = self._receipt(handover.get("receipt_code"))
        if receipt is not None:
            return self._refresh_receipt(receipt, handover)
        existing_numbers = []
        for row in store.domain_rows(RECEIPTS):
            try:
                existing_numbers.append(int(str(row.get("receipt_code", "")).rsplit("-", 1)[-1]))
            except ValueError:
                continue
        number = max(existing_numbers, default=100)
        receipt_code = f"OUT-2026-{number + 1:04d}"
        while self._receipt(receipt_code) is not None:
            number += 1
            receipt_code = f"OUT-2026-{number + 1:04d}"
        receipt = {
            "receipt_code": receipt_code,
            "handover_code": handover["handover_code"],
            "kit_code": handover["kit_code"],
            "route_code": handover.get("route_code"),
            "issued_at": _now(),
            "updated_at": _now(),
            "status": "待补齐",
            "complete": False,
            "missing_parts": [],
            "items": [],
            "recipient": handover.get("recipient"),
        }
        store.domain_rows(RECEIPTS).append(receipt)
        handover["receipt_code"] = receipt_code
        # 有效出库一产生，同套件其它待交接单立即阻塞（并发时只留一笔）。
        for other in self._kit_handovers(handover["kit_code"]):
            if other["handover_code"] == handover["handover_code"]:
                continue
            if other.get("status") == "待交接":
                self._block_handover(other, handover)
        return self._refresh_receipt(receipt, handover)

    def _refresh_receipt(
        self,
        receipt: dict[str, Any] | None,
        handover: dict[str, Any],
    ) -> dict[str, Any] | None:
        if receipt is None:
            return None
        if handover.get("receipt_code") != receipt.get("receipt_code"):
            return receipt
        items = []
        missing = []
        for line in handover.get("lines", []):
            item = self._item(line.get("item_code") or "")
            items.append({
                "item_code": line.get("item_code"),
                "part_key": line.get("part_key"),
                "part_name": line.get("part_name"),
                "model": line.get("model"),
                "line_status": line.get("line_status"),
                "custodian": (item or {}).get("custodian") or "",
                "original_kit_code": line.get("original_kit_code") or handover.get("kit_code"),
                "replaced_item_code": line.get("replaced_item_code"),
                "required": bool(line.get("required")),
            })
            if line.get("required") and line.get("line_status") != "已签领":
                missing.append(str(line.get("part_name")))
        receipt["items"] = items
        receipt["missing_parts"] = missing
        receipt["complete"] = not missing
        receipt["status"] = "已齐备" if not missing else "待补齐"
        receipt["updated_at"] = _now()
        receipt["recipient"] = handover.get("recipient")
        return receipt

    def _refresh_handover_status(self, handover: dict[str, Any]) -> None:
        if handover.get("status") in {"已取消", "已阻塞"}:
            return
        missing = self._missing_required(handover)
        signed = sum(1 for line in handover.get("lines", []) if line.get("line_status") == "已签领")
        if not missing:
            handover["status"] = "已完成"
        elif signed:
            handover["status"] = "部分签领"
        elif handover.get("receipt_code"):
            handover["status"] = "交接中"
        else:
            handover["status"] = "待交接"

    def _sync_kit_custody(self, handover: dict[str, Any], receipt: dict[str, Any] | None) -> None:
        kit = self._kit(handover["kit_code"])
        if kit is None:
            return
        if handover.get("status") == "已完成":
            kit["status"] = "已出库"
            kit["custodian"] = handover.get("recipient")
        elif handover.get("status") in {"已归还", "已取消"}:
            kit["status"] = "在库"
            kit["custodian"] = "仓库"
        elif handover.get("status") in {"部分签领", "交接中"}:
            kit["status"] = "部分签领"
            kit["custodian"] = handover.get("recipient")
        kit["custody_handover_code"] = handover.get("handover_code")
        kit["active_receipt_code"] = handover.get("receipt_code")
        entry = next((row for row in store.rows(self.MODULE)
                      if row.get("kit_code") == handover["kit_code"]), None)
        if entry is not None:
            entry["装备状态"] = kit.get("status")
            entry["配备人员"] = handover.get("recipient") or entry.get("配备人员")
            if receipt and receipt.get("complete"):
                entry["status"] = "已配备"
                entry["pending"] = False

    # ------------------------------------------------------------------
    # 巡护出发：必须凭完整套件出库回执
    # ------------------------------------------------------------------
    def confirm_departure(
        self,
        *,
        route_code: str,
        receipt_code: str | None = None,
        handover_code: str | None = None,
        operator: str = "巡护队长",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        with _LOCK:
            cached = self._token_result(idempotency_key, "departure")
            if cached is not None:
                return cached
            route = self._route(route_code)
            if route is None:
                return {"ok": False, "message": f"巡护路线 {route_code} 不存在"}
            receipt = self._receipt(receipt_code)
            if receipt is None and handover_code:
                handover = self._handover(handover_code)
                receipt = self._receipt(handover.get("receipt_code")) if handover else None
            if receipt is None:
                candidates = [
                    self._receipt(kit.get("active_receipt_code"))
                    for kit in store.domain_rows(KITS)
                    if kit.get("route_code") == route_code
                    or int(kit.get("patrol_route_id") or 0) == int(route["id"])
                ]
                candidates = [row for row in candidates if row]
                complete = [row for row in candidates if row.get("complete")]
                receipt = complete[0] if complete else (candidates[0] if candidates else None)
            if receipt is None:
                return {
                    "ok": False,
                    "message": f"路线「{route.get('路线名称')}」没有套件出库回执，不能确认出发",
                    "route": route,
                    "missing_parts": ["整套装备"],
                }
            # 用回执重新核对实物，而不是相信前端传的“已齐装”。
            handover = self._handover(receipt["handover_code"])
            if handover is None:
                return {"ok": False, "message": f"回执 {receipt['receipt_code']} 对应交接单已不存在"}
            receipt = self._refresh_receipt(receipt, handover) or receipt
            if not receipt.get("complete"):
                return {
                    "ok": False,
                    "message": (
                        f"套件 {receipt['kit_code']} 缺少{('、'.join(receipt['missing_parts']))}，"
                        f"不能确认巡护出发"
                    ),
                    "route": route,
                    "receipt": receipt,
                    "missing_parts": receipt.get("missing_parts", []),
                }
            if receipt.get("route_code") not in {route_code, None} and int(route["id"]) != int(
                self._kit(receipt["kit_code"]).get("patrol_route_id") or 0
            ):
                return {
                    "ok": False,
                    "message": f"回执 {receipt['receipt_code']} 不属于路线「{route.get('路线名称')}」",
                    "route": route,
                    "receipt": receipt,
                }
            if not receipt.get("complete"):
                return {"ok": False, "message": "回执未齐装"}

            existing = next(
                (row for row in store.domain_rows(DEPARTURES)
                 if row.get("receipt_code") == receipt["receipt_code"]
                 and row.get("status") == "已确认出发"),
                None,
            )
            if existing:
                result = {
                    "ok": True,
                    "message": f"回执 {receipt['receipt_code']} 已确认出发，无需重复确认",
                    "departure": deepcopy(existing),
                    "receipt": receipt,
                    "already_confirmed": True,
                }
                self._remember(idempotency_key, "departure", handover["handover_code"], result)
                return result

            departure = {
                "departure_code": f"DEP-2026-{len(store.domain_rows(DEPARTURES)) + 1:04d}",
                "route_code": route_code,
                "route_id": route["id"],
                "route_name": route.get("路线名称"),
                "receipt_code": receipt["receipt_code"],
                "handover_code": handover["handover_code"],
                "kit_code": receipt["kit_code"],
                "recipient": handover.get("recipient"),
                "confirmed_at": _now(),
                "operator": operator,
                "status": "已确认出发",
            }
            store.domain_rows(DEPARTURES).append(departure)
            handover["status"] = "已完成"
            handover["updated_at"] = _now()
            self._refresh_handover_status(handover)
            self._sync_kit_custody(handover, receipt)
            result = {
                "ok": True,
                "message": (
                    f"巡护路线「{route.get('路线名称')}」凭回执 {receipt['receipt_code']} "
                    f"核对齐装，已确认 {handover.get('recipient')} 出发"
                ),
                "departure": departure,
                "receipt": receipt,
                "handover": self.handover_detail(handover["handover_code"]),
            }
            self._remember(idempotency_key, "departure", handover["handover_code"], result)
            return result

    def departures(self) -> list[dict[str, Any]]:
        return [deepcopy(row) for row in store.domain_rows(DEPARTURES)]

    # ------------------------------------------------------------------
    # 幂等令牌：断线重试返回原结果（含原出库回执）
    # ------------------------------------------------------------------
    def _token_result(self, key: str | None, action: str) -> dict[str, Any] | None:
        if not key:
            return None
        for token in store.domain_rows(TOKENS):
            if token.get("key") == key and token.get("action") == action:
                result = deepcopy(token.get("result") or {})
                result["retry_of"] = token.get("handover_code")
                result["idempotent_replay"] = True
                return result
        return None

    def _remember(
        self,
        key: str | None,
        action: str,
        handover_code: str,
        result: dict[str, Any] | None,
    ) -> None:
        if not key:
            return
        store.domain_rows(TOKENS).append({
            "key": key,
            "action": action,
            "handover_code": handover_code,
            "result": deepcopy(result) if result is not None else None,
            "created_at": _now(),
        })

    # ------------------------------------------------------------------
    # 通用动作扩展
    # ------------------------------------------------------------------
    def run_domain_action(
        self,
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """装备交接动作的统一入口，供 /api/equipment-handovers/actions 调用。"""
        handlers = {
            "登记交接": lambda: self.create_handover(
                kit_code=str(payload.get("kit_code", "")),
                recipient=str(payload.get("recipient", "")),
                operator=str(payload.get("operator", "仓管")),
                route_code=payload.get("route_code"),
                shift=payload.get("shift") or payload.get("班次"),
                idempotency_key=payload.get("idempotency_key"),
            ),
            "签领实物": lambda: self.sign_item(
                str(payload.get("handover_code", "")),
                str(payload.get("item_code", "")),
                recipient=payload.get("recipient"),
                operator=str(payload.get("operator", "仓管")),
                idempotency_key=payload.get("idempotency_key"),
            ),
            "补件换件": lambda: self.replace_part(
                str(payload.get("handover_code", "")),
                part_key=str(payload.get("part_key", "")),
                new_item_code=str(payload.get("new_item_code", "")),
                operator=str(payload.get("operator", "仓管")),
                note=str(payload.get("note", "")),
            ),
            "停用实物": lambda: self.disable_item(
                str(payload.get("item_code", "")),
                reason=str(payload.get("reason", "")),
                operator=str(payload.get("operator", "仓管")),
            ),
            "归还实物": lambda: self.return_item(
                str(payload.get("handover_code", "")),
                str(payload.get("item_code", "")),
                operator=str(payload.get("operator", "仓管")),
                note=str(payload.get("note", "")),
            ),
            "接班同步": lambda: self.sync_handover(
                str(payload.get("handover_code", "")),
                operator=str(payload.get("operator", "接班仓管")),
                shift=payload.get("shift") or payload.get("班次"),
            ),
            "取消交接": lambda: self.cancel_handover(
                str(payload.get("handover_code", "")),
                operator=str(payload.get("operator", "仓管")),
                reason=str(payload.get("note", "")),
            ),
            "确认出发": lambda: self.confirm_departure(
                route_code=str(payload.get("route_code", "")),
                receipt_code=payload.get("receipt_code"),
                handover_code=payload.get("handover_code"),
                operator=str(payload.get("operator", "巡护队长")),
                idempotency_key=payload.get("idempotency_key"),
            ),
        }
        handler = handlers.get(action)
        if handler is None:
            return {"ok": False, "message": f"动作「{action}」不属于装备交接可执行范围"}
        return handler()

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        kits = store.domain_rows(KITS)
        receipts = store.domain_rows(RECEIPTS)
        base.update({
            "kits": len(kits),
            "active_receipts": sum(1 for row in receipts if row.get("status") != "已归还"),
            "complete_receipts": sum(1 for row in receipts if row.get("complete")),
            "handovers": len(store.domain_rows(HANDOVERS)),
            "signoffs": len(store.domain_rows(SIGNOFFS)),
            "departures": len(store.domain_rows(DEPARTURES)),
        })
        return base
