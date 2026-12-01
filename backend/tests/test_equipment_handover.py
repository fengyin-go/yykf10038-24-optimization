"""装备配备交接领域测试：套件、交接、签领、出库回执、巡护出发。"""
from __future__ import annotations

import concurrent.futures
import threading

import pytest
from fastapi.testclient import TestClient

from app.services.equipment import EquipmentService
from app.store import store


@pytest.fixture(autouse=True)
def reset_domain() -> None:
    store.reset_domain_tables()


@pytest.fixture
def service() -> EquipmentService:
    return EquipmentService()


def _action(client: TestClient, **body):
    resp = client.post("/api/equipment-handovers/actions", json=body)
    assert resp.status_code == 200
    return resp.json()


class TestKitOverview:
    def test_seed_has_three_kits(self, client: TestClient):
        body = client.get("/api/equipment-handovers").json()
        assert body["ok"] is True
        codes = {kit["kit_code"] for kit in body["kits"]}
        assert {"KIT-2026-011", "KIT-2026-012", "KIT-2026-013"} <= codes

    def test_kit_shows_current_custodian_and_receipt(self, client: TestClient):
        body = client.get("/api/equipment-handovers").json()
        kit = next(k for k in body["kits"] if k["kit_code"] == "KIT-2026-011")
        assert kit["custody"]["custodian"] == "巡护队长陈志强"
        assert kit["receipt"]["receipt_code"] == "OUT-2026-0101"
        assert kit["receipt"]["complete"] is False

    def test_equipment_list_decorates_kit_rows(self, client: TestClient):
        body = client.get("/api/equipment").json()
        row = next(item for item in body["items"] if item.get("kit_code") == "KIT-2026-011")
        assert row["当前保管人"] == "巡护队长陈志强"
        assert row["出库回执"] == "OUT-2026-0101"

    def test_overview_still_has_20_modules(self, client: TestClient):
        """领域附表不能污染 20 个业务模块的统计。"""
        assert client.get("/api/health").json()["modules"] == 20
        assert len(client.get("/api/overview").json()["modules"]) == 20


class TestHandoverDetail:
    def test_reentry_shows_each_item_holder_and_original_kit(self, client: TestClient):
        detail = client.get("/api/equipment-handovers/H-2026-101").json()["handover"]
        custody = {item["item_code"]: item for item in detail["items"]}
        assert custody["ITEM-R01"]["custodian"] == "巡护队长陈志强"
        assert custody["ITEM-G01"]["original_kit_code"] == "KIT-2026-011"
        assert custody["ITEM-B01"]["status"] == "已停用"
        # 换件后的实物在回执里保留原套件编号
        receipt_items = {item["item_code"]: item for item in detail["receipt"]["items"]}
        assert receipt_items["ITEM-G01"]["original_kit_code"] == "KIT-2026-011"
        assert receipt_items["ITEM-G01"]["replaced_item_code"] == "ITEM-G01-O"

    def test_replacement_keeps_old_signoff(self, client: TestClient):
        detail = client.get("/api/equipment-handovers/H-2026-101").json()["handover"]
        codes = [row["item_code"] for row in detail["signoffs"]]
        assert "ITEM-G01-O" in codes and "ITEM-G01" in codes
        old = next(row for row in detail["signoffs"] if row["item_code"] == "ITEM-G01-O")
        assert old["original_kit_code"] == "KIT-2026-011"

    def test_unknown_handover_returns_404(self, client: TestClient):
        assert client.get("/api/equipment-handovers/H-NOPE").status_code == 404


class TestSignAndReceipt:
    def test_sign_item_issues_receipt_and_tracks_custodian(self, client: TestClient):
        body = _action(client, action="登记交接", kit_code="KIT-2026-013", recipient="巡护员李海")
        assert body["ok"] is True
        handover_code = body["handover_code"]
        signed = _action(client, action="签领实物", handover_code=handover_code, item_code="ITEM-R03")
        assert signed["ok"] is True
        assert signed["receipt_code"]
        assert signed["receipt"]["items"][0]["custodian"] == "巡护员李海"
        detail = client.get(f"/api/equipment-handovers/{handover_code}").json()["handover"]
        assert detail["items"][0]["custodian"] == "巡护员李海"

    def test_disabled_battery_cannot_be_signed(self, client: TestClient):
        body = _action(client, action="签领实物", handover_code="H-2026-101", item_code="ITEM-B01")
        assert body["ok"] is False
        assert "已停用" in body["message"]

    def test_idempotent_retry_returns_original_receipt(self, client: TestClient):
        body = _action(client, action="登记交接", kit_code="KIT-2026-013", recipient="巡护员李海")
        handover_code = body["handover_code"]
        first = _action(client, action="签领实物", handover_code=handover_code,
                        item_code="ITEM-R03", idempotency_key="retry-1")
        second = _action(client, action="签领实物", handover_code=handover_code,
                         item_code="ITEM-R03", idempotency_key="retry-1")
        assert first["ok"] is True and second["ok"] is True
        assert second["idempotent_replay"] is True
        assert second["receipt_code"] == first["receipt_code"]
        # 只产生一条签领流水，不重复出库
        signoffs = [row for row in store.domain_rows("equipment_signoffs")
                    if row["handover_code"] == handover_code]
        assert len(signoffs) == 1

    def test_sync_handover_exposes_previous_shift_signoffs(self, client: TestClient):
        body = _action(client, action="接班同步", handover_code="H-2026-101", operator="接班仓管", shift="B班")
        assert body["ok"] is True
        assert body["synced_by"] == "接班仓管"
        assert body["handover"]["receipt"]["receipt_code"] == "OUT-2026-0101"
        assert len(body["handover"]["signoffs"]) >= 4
        # 接班后可在原单继续补件或归还
        replaced = _action(client, action="补件换件", handover_code="H-2026-101",
                           part_key="battery", new_item_code="ITEM-B04")
        assert replaced["ok"] is True


class TestConcurrency:
    def test_two_handovers_same_kit_only_one_effective_outbound(self, client: TestClient):
        # 旧列表里两班各自看到这套设备，同时提交领用
        created = [
            _action(client, action="登记交接", kit_code="KIT-2026-013", recipient="巡护员李海"),
            _action(client, action="登记交接", kit_code="KIT-2026-013", recipient="巡护员周涛"),
        ]
        assert all(item["ok"] for item in created)
        codes = [item["handover_code"] for item in created]
        assert len(set(codes)) == 2

        # 同刻各签领一次对讲机，只允许一笔有效出库
        def sign(code: str) -> dict:
            return _action(client, action="签领实物", handover_code=code, item_code="ITEM-R03")

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(sign, codes))

        winners = [row for row in results if row["ok"]]
        assert len(winners) == 1
        receipt_codes = {row["receipt_code"] for row in winners}
        assert len(receipt_codes) == 1
        receipts = [row for row in store.domain_rows("equipment_receipts")
                    if row["kit_code"] == "KIT-2026-013"]
        assert len(receipts) == 1

        # 落败的一张被阻塞但不删除，仍可查看
        loser_code = codes[1] if winners[0]["handover"]["handover_code"] == codes[0] else codes[0]
        detail = client.get(f"/api/equipment-handovers/{loser_code}").json()["handover"]
        assert detail["status"] == "已阻塞"
        assert "只允许一笔有效出库" in detail["blocked_reason"]

    def test_approve_action_merges_duplicate_pending_handovers(self, client: TestClient):
        body = _action(client, action="审批配备", kit_code="KIT-2026-013")
        assert body["ok"] is False
        # 走通用动作接口
        result = client.post("/api/equipment/6/actions", json={"action": "审批配备"}).json()
        assert result["ok"] is True
        assert "已保留" in result["message"]
        statuses = [row["status"] for row in store.domain_rows("equipment_handovers")
                    if row["kit_code"] == "KIT-2026-013"]
        assert statuses.count("待交接") == 1
        assert statuses.count("已阻塞") == 1


class TestDeparture:
    def test_incomplete_kit_cannot_confirm_departure(self, client: TestClient):
        body = _action(client, action="确认出发", route_code="ROUTE-A")
        assert body["ok"] is False
        assert "不能确认" in body["message"] or "缺少" in body["message"]
        assert body["missing_parts"]

    def test_complete_receipt_enables_departure(self, client: TestClient):
        body = _action(client, action="登记交接", kit_code="KIT-2026-013", recipient="巡护员李海")
        code = body["handover_code"]
        for item_code in ("ITEM-R03", "ITEM-B04", "ITEM-G03", "ITEM-L03"):
            result = _action(client, action="签领实物", handover_code=code, item_code=item_code)
            assert result["ok"] is True
        ready = client.get("/api/equipment-handovers/route/ROUTE-A").json()
        kit_row = next(row for row in ready["kits"] if row["kit_code"] == "KIT-2026-013")
        assert kit_row["complete"] is True
        departure = _action(client, action="确认出发", route_code="ROUTE-A",
                            receipt_code=kit_row["receipt_code"])
        assert departure["ok"] is True
        assert departure["departure"]["recipient"] == "巡护员李海"
        # 重复确认返回同一条出发记录
        again = _action(client, action="确认出发", route_code="ROUTE-A",
                        receipt_code=kit_row["receipt_code"])
        assert again["ok"] is True
        assert again["already_confirmed"] is True

    def test_route_readiness_reports_missing_parts(self, client: TestClient):
        body = client.get("/api/equipment-handovers/route/ROUTE-B").json()
        assert body["can_depart"] is False
        kit_row = next(row for row in body["kits"] if row["kit_code"] == "KIT-2026-012")
        assert "电池" in kit_row["missing_parts"]


class TestBatteryScenario:
    """对讲机已交给巡护员，仓库只剩一块兼容替代电池，两条出发申请同刻来到柜台。"""

    def test_only_compatible_kit_can_depart_and_other_handover_stays_recoverable(self, client: TestClient):
        # 同一块 ITEM-B03 只能补进 B 班（JT-900）的套件，A 班对讲机是 JT-860 不兼容
        wrong = _action(client, action="补件换件", handover_code="H-2026-101",
                        part_key="battery", new_item_code="ITEM-B03")
        assert wrong["ok"] is False
        assert "不兼容" in wrong["message"]

        right = _action(client, action="补件换件", handover_code="H-2026-103",
                        part_key="battery", new_item_code="ITEM-B03")
        assert right["ok"] is True
        assert right["handover"]["lines"][1]["item_code"] == "ITEM-B03"
        assert right["handover"]["lines"][1]["line_status"] == "待签领"
        # 补件登记还不算齐装，签领后才形成完整回执
        assert right["receipt"]["complete"] is False

        # 签领替代电池后 B 班可出发
        signed = _action(client, action="签领实物", handover_code="H-2026-103", item_code="ITEM-B03")
        assert signed["ok"] is True
        route_b = client.get("/api/equipment-handovers/route/ROUTE-B").json()
        assert route_b["can_depart"] is True
        departure = _action(client, action="确认出发", route_code="ROUTE-B",
                            receipt_code=signed["receipt_code"])
        assert departure["ok"] is True

        # A 班仍在原单上补件/归还，不被删单
        a_detail = client.get("/api/equipment-handovers/H-2026-101").json()["handover"]
        assert a_detail["receipt"]["receipt_code"] == "OUT-2026-0101"
        assert a_detail["can_depart"] is False
        returned = _action(client, action="归还实物", handover_code="H-2026-101", item_code="ITEM-R01")
        assert returned["ok"] is True
        assert returned["handover"]["items"]
        route_a = client.get("/api/equipment-handovers/route/ROUTE-A").json()
        assert route_a["can_depart"] is False

    def test_missing_battery_blocks_departure_until_replacement(self, client: TestClient):
        blocked = _action(client, action="确认出发", route_code="ROUTE-B")
        assert blocked["ok"] is False
        assert "电池" in "、".join(blocked["missing_parts"])

        replaced = _action(client, action="补件换件", handover_code="H-2026-103",
                           part_key="battery", new_item_code="ITEM-B03")
        signed = _action(client, action="签领实物", handover_code="H-2026-103", item_code="ITEM-B03")
        assert replaced["ok"] and signed["ok"]
        departure = _action(client, action="确认出发", route_code="ROUTE-B")
        assert departure["ok"] is True


class TestCrossDashboardReadiness:
    def test_dashboard_exposes_equipment_readiness_without_breaking_counts(self, client: TestClient):
        dash = client.get("/api/cross/dashboard").json()["dashboard"]
        assert "route_equipment_readiness" in dash
        assert dash["cross_module_stats"]["active_cross_flows"] == 7
        rows = dash["route_equipment_readiness"]
        assert any(row["route_id"] == 1 for row in rows)
        assert all("can_depart" in row for row in rows)
