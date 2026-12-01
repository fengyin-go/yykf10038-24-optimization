"""装备配备交接领域种子数据。

这里的表不属于 20 个业务模块，只服务于「成套装备 → 交接 → 签领 → 出库回执 → 巡护出发」这条链路：

- equipment_kits      套件（一件套件由多个部件组成）
- equipment_items     实物（对讲机、电池、GPS、手电等，逐件记录保管人）
- equipment_handovers 交接记录（一张单对应一次领用，同一套件可重复领用但只能有一笔有效出库）
- equipment_signoffs  签领流水（只追加，不删除；换件后旧签领仍在）
- equipment_receipts  套件出库回执（出发和路线核对都以它为准）
- equipment_departures 巡护出发确认
- equipment_tokens    幂等令牌（断线重试沿用原回执）
"""
from __future__ import annotations

from typing import Any

_SEED_TIME = "2026-12-01 08:00"

_SEED_DOMAIN_ROWS: dict[str, list[dict[str, Any]]] = {
    "equipment_kits": [
        {
            "kit_code": "KIT-2026-011",
            "kit_name": "云顶山脊巡护套件",
            "route_code": "ROUTE-A",
            "patrol_route_id": 1,
            "equipment_id": 4,
            "status": "部分签领",
            "custodian": "巡护队长陈志强",
            "custody_handover_code": "H-2026-101",
            "active_receipt_code": "OUT-2026-0101",
            "parts": [
                {"part_key": "radio", "part_name": "对讲机", "model": "JT-860", "required": True},
                {"part_key": "battery", "part_name": "电池", "model": "JT-860", "required": True},
                {"part_key": "gps", "part_name": "GPS手持终端", "model": "GPS-67", "required": True},
                {"part_key": "torch", "part_name": "强光手电", "model": "T-20", "required": True},
            ],
            "note": "夜间巡护和火情监测使用",
        },
        {
            "kit_code": "KIT-2026-012",
            "kit_name": "河谷湿地巡护套件",
            "route_code": "ROUTE-B",
            "patrol_route_id": 2,
            "equipment_id": 5,
            "status": "部分签领",
            "custodian": "巡护员王永康",
            "custody_handover_code": "H-2026-103",
            "active_receipt_code": "OUT-2026-0103",
            "parts": [
                {"part_key": "radio", "part_name": "对讲机", "model": "JT-900", "required": True},
                {"part_key": "battery", "part_name": "电池", "model": "JT-900", "required": True},
                {"part_key": "gps", "part_name": "GPS手持终端", "model": "GPS-67", "required": True},
                {"part_key": "torch", "part_name": "强光手电", "model": "T-20", "required": True},
            ],
            "note": "湿地水鸟监测使用",
        },
        {
            "kit_code": "KIT-2026-013",
            "kit_name": "应急备勤套件",
            "route_code": "ROUTE-A",
            "patrol_route_id": 1,
            "equipment_id": 6,
            "status": "在库",
            "custodian": "仓库",
            "custody_handover_code": None,
            "active_receipt_code": None,
            "parts": [
                {"part_key": "radio", "part_name": "对讲机", "model": "JT-860", "required": True},
                {"part_key": "battery", "part_name": "电池", "model": "JT-860", "required": True},
                {"part_key": "gps", "part_name": "GPS手持终端", "model": "GPS-67", "required": True},
                {"part_key": "torch", "part_name": "强光手电", "model": "T-20", "required": True},
            ],
            "note": "旧列表里两班同时看到、均提出领用",
        },
    ],
    "equipment_items": [
        {
            "item_code": "ITEM-R01", "part_key": "radio", "part_name": "对讲机",
            "model": "JT-860", "kit_code": "KIT-2026-011", "status": "已签领",
            "custodian": "巡护队长陈志强", "current_handover_code": "H-2026-101",
            "original_kit_code": "KIT-2026-011", "note": "签领对讲机后信号中断，未继续办理",
        },
        {
            "item_code": "ITEM-B01", "part_key": "battery", "part_name": "电池",
            "model": "JT-860", "kit_code": "KIT-2026-011", "status": "已停用",
            "custodian": "", "current_handover_code": "H-2026-101",
            "original_kit_code": "KIT-2026-011", "note": "维修结果：电池鼓包，禁止出库",
        },
        {
            "item_code": "ITEM-G01", "part_key": "gps", "part_name": "GPS手持终端",
            "model": "GPS-67", "kit_code": "KIT-2026-011", "status": "已签领",
            "custodian": "巡护队长陈志强", "current_handover_code": "H-2026-101",
            "original_kit_code": "KIT-2026-011", "note": "由 ITEM-G01-O 换件后签领",
        },
        {
            "item_code": "ITEM-G01-O", "part_key": "gps", "part_name": "GPS手持终端",
            "model": "GPS-67", "kit_code": "KIT-2026-011", "status": "已换下",
            "custodian": "", "current_handover_code": "H-2026-101",
            "original_kit_code": "KIT-2026-011", "note": "屏幕损坏换下，原签领流水保留",
        },
        {
            "item_code": "ITEM-L01", "part_key": "torch", "part_name": "强光手电",
            "model": "T-20", "kit_code": "KIT-2026-011", "status": "待签领",
            "custodian": "", "current_handover_code": "H-2026-101",
            "original_kit_code": "KIT-2026-011", "note": "待发放",
        },
        {
            "item_code": "ITEM-R02", "part_key": "radio", "part_name": "对讲机",
            "model": "JT-900", "kit_code": "KIT-2026-012", "status": "已签领",
            "custodian": "巡护员王永康", "current_handover_code": "H-2026-103",
            "original_kit_code": "KIT-2026-012", "note": "可配对 JT-900 兼容电池",
        },
        {
            "item_code": "ITEM-B02", "part_key": "battery", "part_name": "电池",
            "model": "JT-900", "kit_code": "KIT-2026-012", "status": "已停用",
            "custodian": "", "current_handover_code": "H-2026-103",
            "original_kit_code": "KIT-2026-012", "note": "已送检，原套件缺电池",
        },
        {
            "item_code": "ITEM-G02", "part_key": "gps", "part_name": "GPS手持终端",
            "model": "GPS-67", "kit_code": "KIT-2026-012", "status": "已签领",
            "custodian": "巡护员王永康", "current_handover_code": "H-2026-103",
            "original_kit_code": "KIT-2026-012", "note": "",
        },
        {
            "item_code": "ITEM-L02", "part_key": "torch", "part_name": "强光手电",
            "model": "T-20", "kit_code": "KIT-2026-012", "status": "已签领",
            "custodian": "巡护员王永康", "current_handover_code": "H-2026-103",
            "original_kit_code": "KIT-2026-012", "note": "",
        },
        {
            "item_code": "ITEM-B03", "part_key": "battery", "part_name": "电池",
            "model": "JT-900", "kit_code": "", "status": "在库",
            "custodian": "仓库", "current_handover_code": None,
            "original_kit_code": "", "note": "仓库仅剩的一块兼容替代电池，只配 JT-900",
        },
        {
            "item_code": "ITEM-R03", "part_key": "radio", "part_name": "对讲机",
            "model": "JT-860", "kit_code": "KIT-2026-013", "status": "在库",
            "custodian": "仓库", "current_handover_code": None,
            "original_kit_code": "KIT-2026-013", "note": "",
        },
        {
            "item_code": "ITEM-B04", "part_key": "battery", "part_name": "电池",
            "model": "JT-860", "kit_code": "KIT-2026-013", "status": "在库",
            "custodian": "仓库", "current_handover_code": None,
            "original_kit_code": "KIT-2026-013", "note": "",
        },
        {
            "item_code": "ITEM-G03", "part_key": "gps", "part_name": "GPS手持终端",
            "model": "GPS-67", "kit_code": "KIT-2026-013", "status": "在库",
            "custodian": "仓库", "current_handover_code": None,
            "original_kit_code": "KIT-2026-013", "note": "",
        },
        {
            "item_code": "ITEM-L03", "part_key": "torch", "part_name": "强光手电",
            "model": "T-20", "kit_code": "KIT-2026-013", "status": "在库",
            "custodian": "仓库", "current_handover_code": None,
            "original_kit_code": "KIT-2026-013", "note": "",
        },
    ],
    "equipment_handovers": [
        {
            "handover_code": "H-2026-101",
            "kit_code": "KIT-2026-011",
            "recipient": "巡护队长陈志强",
            "班次": "A班",
            "operator": "仓管李梅",
            "route_code": "ROUTE-A",
            "status": "部分签领",
            "created_at": "2026-12-01 07:40",
            "updated_at": "2026-12-01 08:12",
            "receipt_code": "OUT-2026-0101",
            "last_synced_by": None,
            "last_synced_at": None,
            "lines": [
                {"part_key": "radio", "part_name": "对讲机", "item_code": "ITEM-R01",
                 "model": "JT-860", "required": True, "line_status": "已签领",
                 "signed_by": "巡护队长陈志强", "signed_at": "2026-12-01 08:10",
                 "original_kit_code": "KIT-2026-011", "replaced_item_code": None},
                {"part_key": "battery", "part_name": "电池", "item_code": "ITEM-B01",
                 "model": "JT-860", "required": True, "line_status": "已停用",
                 "signed_by": "", "signed_at": None,
                 "original_kit_code": "KIT-2026-011", "replaced_item_code": None},
                {"part_key": "gps", "part_name": "GPS手持终端", "item_code": "ITEM-G01",
                 "model": "GPS-67", "required": True, "line_status": "已签领",
                 "signed_by": "巡护队长陈志强", "signed_at": "2026-12-01 08:11",
                 "original_kit_code": "KIT-2026-011", "replaced_item_code": "ITEM-G01-O"},
                {"part_key": "torch", "part_name": "强光手电", "item_code": "ITEM-L01",
                 "model": "T-20", "required": True, "line_status": "待签领",
                 "signed_by": "", "signed_at": None,
                 "original_kit_code": "KIT-2026-011", "replaced_item_code": None},
            ],
        },
        {
            "handover_code": "H-2026-103",
            "kit_code": "KIT-2026-012",
            "recipient": "巡护员王永康",
            "班次": "B班",
            "operator": "仓管赵强",
            "route_code": "ROUTE-B",
            "status": "部分签领",
            "created_at": "2026-12-01 07:45",
            "updated_at": "2026-12-01 08:20",
            "receipt_code": "OUT-2026-0103",
            "last_synced_by": None,
            "last_synced_at": None,
            "lines": [
                {"part_key": "radio", "part_name": "对讲机", "item_code": "ITEM-R02",
                 "model": "JT-900", "required": True, "line_status": "已签领",
                 "signed_by": "巡护员王永康", "signed_at": "2026-12-01 08:15",
                 "original_kit_code": "KIT-2026-012", "replaced_item_code": None},
                {"part_key": "battery", "part_name": "电池", "item_code": "ITEM-B02",
                 "model": "JT-900", "required": True, "line_status": "已停用",
                 "signed_by": "", "signed_at": None,
                 "original_kit_code": "KIT-2026-012", "replaced_item_code": None},
                {"part_key": "gps", "part_name": "GPS手持终端", "item_code": "ITEM-G02",
                 "model": "GPS-67", "required": True, "line_status": "已签领",
                 "signed_by": "巡护员王永康", "signed_at": "2026-12-01 08:17",
                 "original_kit_code": "KIT-2026-012", "replaced_item_code": None},
                {"part_key": "torch", "part_name": "强光手电", "item_code": "ITEM-L02",
                 "model": "T-20", "required": True, "line_status": "已签领",
                 "signed_by": "巡护员王永康", "signed_at": "2026-12-01 08:18",
                 "original_kit_code": "KIT-2026-012", "replaced_item_code": None},
            ],
        },
        {
            "handover_code": "H-2026-104",
            "kit_code": "KIT-2026-013",
            "recipient": "巡护员李海",
            "班次": "A班",
            "operator": "仓管李梅",
            "route_code": "ROUTE-A",
            "status": "待交接",
            "created_at": "2026-12-01 08:05",
            "updated_at": "2026-12-01 08:05",
            "receipt_code": None,
            "last_synced_by": None,
            "last_synced_at": None,
            "lines": [
                {"part_key": part_key, "part_name": part_name, "item_code": item_code,
                 "model": model, "required": True, "line_status": "待签领",
                 "signed_by": "", "signed_at": None,
                 "original_kit_code": "KIT-2026-013", "replaced_item_code": None}
                for part_key, part_name, item_code, model in [
                    ("radio", "对讲机", "ITEM-R03", "JT-860"),
                    ("battery", "电池", "ITEM-B04", "JT-860"),
                    ("gps", "GPS手持终端", "ITEM-G03", "GPS-67"),
                    ("torch", "强光手电", "ITEM-L03", "T-20"),
                ]
            ],
        },
        {
            "handover_code": "H-2026-105",
            "kit_code": "KIT-2026-013",
            "recipient": "巡护员周涛",
            "班次": "B班",
            "operator": "仓管赵强",
            "route_code": "ROUTE-A",
            "status": "待交接",
            "created_at": "2026-12-01 08:06",
            "updated_at": "2026-12-01 08:06",
            "receipt_code": None,
            "last_synced_by": None,
            "last_synced_at": None,
            "lines": [
                {"part_key": part_key, "part_name": part_name, "item_code": item_code,
                 "model": model, "required": True, "line_status": "待签领",
                 "signed_by": "", "signed_at": None,
                 "original_kit_code": "KIT-2026-013", "replaced_item_code": None}
                for part_key, part_name, item_code, model in [
                    ("radio", "对讲机", "ITEM-R03", "JT-860"),
                    ("battery", "电池", "ITEM-B04", "JT-860"),
                    ("gps", "GPS手持终端", "ITEM-G03", "GPS-67"),
                    ("torch", "强光手电", "ITEM-L03", "T-20"),
                ]
            ],
        },
    ],
    "equipment_signoffs": [
        {
            "id": 1, "handover_code": "H-2026-101", "item_code": "ITEM-R01",
            "part_key": "radio", "part_name": "对讲机", "status": "已签领",
            "recipient": "巡护队长陈志强", "班次": "A班", "operator": "仓管李梅",
            "signed_at": "2026-12-01 08:10", "original_kit_code": "KIT-2026-011",
            "replaced_item_code": None, "note": "签领后断线，后续沿用原出库回执",
        },
        {
            "id": 2, "handover_code": "H-2026-101", "item_code": "ITEM-G01-O",
            "part_key": "gps", "part_name": "GPS手持终端", "status": "已签领",
            "recipient": "巡护队长陈志强", "班次": "A班", "operator": "仓管李梅",
            "signed_at": "2026-12-01 08:09", "original_kit_code": "KIT-2026-011",
            "replaced_item_code": None, "note": "旧GPS原始签领，换件后仍保留",
        },
        {
            "id": 3, "handover_code": "H-2026-101", "item_code": "ITEM-G01",
            "part_key": "gps", "part_name": "GPS手持终端", "status": "已签领",
            "recipient": "巡护队长陈志强", "班次": "A班", "operator": "仓管李梅",
            "signed_at": "2026-12-01 08:11", "original_kit_code": "KIT-2026-011",
            "replaced_item_code": "ITEM-G01-O", "note": "换件后重新签领",
        },
        {
            "id": 4, "handover_code": "H-2026-101", "item_code": "ITEM-B01",
            "part_key": "battery", "part_name": "电池", "status": "已停用",
            "recipient": "", "班次": "A班", "operator": "仓管李梅",
            "signed_at": "2026-12-01 08:12", "original_kit_code": "KIT-2026-011",
            "replaced_item_code": None, "note": "维修结果：电池鼓包，停止发放",
        },
        {
            "id": 5, "handover_code": "H-2026-103", "item_code": "ITEM-R02",
            "part_key": "radio", "part_name": "对讲机", "status": "已签领",
            "recipient": "巡护员王永康", "班次": "B班", "operator": "仓管赵强",
            "signed_at": "2026-12-01 08:15", "original_kit_code": "KIT-2026-012",
            "replaced_item_code": None, "note": "",
        },
        {
            "id": 6, "handover_code": "H-2026-103", "item_code": "ITEM-G02",
            "part_key": "gps", "part_name": "GPS手持终端", "status": "已签领",
            "recipient": "巡护员王永康", "班次": "B班", "operator": "仓管赵强",
            "signed_at": "2026-12-01 08:17", "original_kit_code": "KIT-2026-012",
            "replaced_item_code": None, "note": "",
        },
        {
            "id": 7, "handover_code": "H-2026-103", "item_code": "ITEM-L02",
            "part_key": "torch", "part_name": "强光手电", "status": "已签领",
            "recipient": "巡护员王永康", "班次": "B班", "operator": "仓管赵强",
            "signed_at": "2026-12-01 08:18", "original_kit_code": "KIT-2026-012",
            "replaced_item_code": None, "note": "",
        },
        {
            "id": 8, "handover_code": "H-2026-103", "item_code": "ITEM-B02",
            "part_key": "battery", "part_name": "电池", "status": "已停用",
            "recipient": "", "班次": "B班", "operator": "仓管赵强",
            "signed_at": "2026-12-01 08:20", "original_kit_code": "KIT-2026-012",
            "replaced_item_code": None, "note": "原电池送检，等待兼容替代电池",
        },
    ],
    "equipment_receipts": [
        {
            "receipt_code": "OUT-2026-0101",
            "handover_code": "H-2026-101",
            "kit_code": "KIT-2026-011",
            "route_code": "ROUTE-A",
            "issued_at": "2026-12-01 08:10",
            "updated_at": "2026-12-01 08:12",
            "status": "待补齐",
            "complete": False,
            "missing_parts": ["电池", "强光手电"],
            "items": [
                {"item_code": "ITEM-R01", "part_key": "radio", "part_name": "对讲机",
                 "model": "JT-860", "line_status": "已签领", "custodian": "巡护队长陈志强"},
                {"item_code": "ITEM-B01", "part_key": "battery", "part_name": "电池",
                 "model": "JT-860", "line_status": "已停用", "custodian": ""},
                {"item_code": "ITEM-G01", "part_key": "gps", "part_name": "GPS手持终端",
                 "model": "GPS-67", "line_status": "已签领", "custodian": "巡护队长陈志强"},
                {"item_code": "ITEM-L01", "part_key": "torch", "part_name": "强光手电",
                 "model": "T-20", "line_status": "待签领", "custodian": ""},
            ],
        },
        {
            "receipt_code": "OUT-2026-0103",
            "handover_code": "H-2026-103",
            "kit_code": "KIT-2026-012",
            "route_code": "ROUTE-B",
            "issued_at": "2026-12-01 08:15",
            "updated_at": "2026-12-01 08:20",
            "status": "待补齐",
            "complete": False,
            "missing_parts": ["电池"],
            "items": [
                {"item_code": "ITEM-R02", "part_key": "radio", "part_name": "对讲机",
                 "model": "JT-900", "line_status": "已签领", "custodian": "巡护员王永康"},
                {"item_code": "ITEM-B02", "part_key": "battery", "part_name": "电池",
                 "model": "JT-900", "line_status": "已停用", "custodian": ""},
                {"item_code": "ITEM-G02", "part_key": "gps", "part_name": "GPS手持终端",
                 "model": "GPS-67", "line_status": "已签领", "custodian": "巡护员王永康"},
                {"item_code": "ITEM-L02", "part_key": "torch", "part_name": "强光手电",
                 "model": "T-20", "line_status": "已签领", "custodian": "巡护员王永康"},
            ],
        },
    ],
    "equipment_departures": [],
    "equipment_tokens": [],
}


def seed_domain_rows() -> dict[str, list[dict[str, Any]]]:
    """返回一份全新的领域种子数据，避免测试之间共享可变对象。"""
    from copy import deepcopy

    return deepcopy(_SEED_DOMAIN_ROWS)
