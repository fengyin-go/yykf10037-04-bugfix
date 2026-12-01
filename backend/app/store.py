"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
支持跨模块数据关联查询。
"""
from __future__ import annotations

import threading
from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self) -> None:
        # 动作接口在同步线程池里执行，同一预警可能被多个值班窗口同时提交；
        # 用可重入锁把「校验 + 落库 + 生成凭据」收成一个原子步骤。
        self.lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        """把内存数据恢复为示例数据，供测试与本地重放场景使用。"""
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 发布凭据是动作产生的一次性授权，不登记为业务模块（不出现在导航和概览里）。
        self.publication_credentials: list[dict[str, Any]] = []
        self._credential_seq = 0
        # 启用记录按「发布凭据 + 场所」幂等，重复提交不会追加第二份。
        self.shelter_activations: list[dict[str, Any]] = []
        self._activation_seq = 0

    def next_credential_id(self) -> int:
        self._credential_seq += 1
        return self._credential_seq

    def next_activation_id(self) -> int:
        self._activation_seq += 1
        return self._activation_seq

    def credentials(self) -> list[dict[str, Any]]:
        return self.publication_credentials

    def activations(self) -> list[dict[str, Any]]:
        return self.shelter_activations

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def summarize(self, module: str) -> dict[str, Any]:
        """返回模块的一个快速摘要，含按状态的分布。"""
        rows = self.rows(module)
        by_status: dict[str, int] = {}
        for row in rows:
            s = row.get("status", "未知")
            by_status[s] = by_status.get(s, 0) + 1
        return {
            "module": module,
            "total": len(rows),
            "pending": sum(1 for r in rows if r.get("pending")),
            "abnormal": sum(1 for r in rows if r.get("abnormal")),
            "by_status": by_status,
        }

    def find_by_ref(self, module: str, ref_field: str, ref_id: int) -> list[dict[str, Any]]:
        """按外部引用字段查找关联记录。

        例如 find_by_ref("team_deploy", "disaster_event_id", 1)
        返回所有关联到灾害事件1的队伍调度记录。
        """
        if module not in self._tables:
            return []
        return [r for r in self._tables[module] if r.get(ref_field) == ref_id]

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "记录总数", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常记录", "value": sum(int(item["abnormal"]) for item in modules)},
            {"label": "活跃灾害事件", "value": sum(
                1 for r in self.rows("disaster_event") if r.get("status") == "处置中")},
            {"label": "跨模块关联", "value": self._count_cross_refs()},
        ]
        return {"cards": cards, "modules": modules}

    def _count_cross_refs(self) -> int:
        """统计跨模块引用字段的总数。"""
        ref_fields = ["disaster_event_id", "team_deploy_id", "damage_id",
                      "warning_id", "supply_station_id"]
        count = 0
        for module in self.module_names():
            for row in self.rows(module):
                for ref in ref_fields:
                    if ref in row and row[ref] is not None:
                        count += 1
        return count


store = Store()