"""避难场所领域服务：场所启用消费本场所对应的预警发布凭据。

规则：
- 只有本场所对应发布的预警已经生效（已确认接收）后，才能办理启用。
- 发布范围没覆盖本场所时保持原安排，不占用其他区域的凭据。
- 启用按「发布凭据 + 场所」幂等，重复提交只保留一份启用记录。
- 准备失败时，场所页能看到等的是哪一条预警，接收恢复后可继续启用。
"""
from __future__ import annotations

from typing import Any

from app.services import publication
from app.services.base import BaseModuleService
from app.store import store


class ShelterService(BaseModuleService):
    MODULE = "shelter"
    ENTITY = "场所"
    OPERATION_TERM = "确认准备"
    LIST_FIELDS = ["场所名称", "场所类型", "容纳人数", "所在区域", "设施情况", "管理单位", "场所状态", "备注说明"]
    REQUIRED_FIELDS = ["场所名称", "场所类型", "容纳人数"]
    STATUS_ORDER = ["草稿", "待准备", "已启用", "已关闭"]
    ACTION_RULES = {"确认准备": "已启用", "扩容调整": "待准备", "关闭撤离": "已关闭"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "确认准备":
                return self._activate(entry)
            if action == "扩容调整":
                return self._expand(entry)
            if action == "关闭撤离":
                return self._close(entry)
            return super().run_action(entry_id, action)

    def _activate(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        prior_status = entry.get("status")
        prior_record_no = entry.get("启用记录编号") or ""
        record, credential, error = publication.activate_shelter(entry)
        if record is None:
            waiting = entry.get("关联预警编号") or entry.get("待确认预警编号") or ""
            if waiting and waiting not in error:
                error = f"等待预警{waiting}；{error}"
            return None, f"{self.ENTITY}未办理启用：{error}"

        entry["status"] = "已启用"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["场所状态"] = "已启用"
        if prior_status == "已启用" and prior_record_no == record.get("启用记录编号"):
            return entry, (
                f"{self.ENTITY}此前已按预警{record.get('预警编号')}启用"
                f"（记录{record.get('启用记录编号')}），本次重复提交不再新增启用记录"
            )
        return entry, (
            f"{self.ENTITY}已确认准备并启用（记录{record.get('启用记录编号')}），"
            f"消费发布凭据{record.get('凭据编号')}，可开始接待"
        )

    def _expand(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == "已启用":
            return None, f"{self.ENTITY}已启用，不能退回待准备；如需调整容量请在原启用记录上扩容"
        entry["status"] = "待准备"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["场所状态"] = "待准备"
        return entry, f"{self.ENTITY}已扩容调整"

    def _close(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        entry["status"] = "已关闭"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["场所状态"] = "已关闭"
        record_no = entry.get("启用记录编号")
        if record_no:
            for record in store.activations():
                if record.get("启用记录编号") == record_no:
                    record["status"] = "已关闭"
                    record["离场时间"] = publication.now_stamp()
                    record["办理结果"] = "按原启用记录办离场，场所已正常收尾"
                    break
            return entry, f"{self.ENTITY}已关闭撤离，原启用记录{record_no}同步办理离场收尾"
        return entry, f"{self.ENTITY}已关闭撤离"
