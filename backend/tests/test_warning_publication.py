"""预警发布凭据与避难场所启用的端到端测试。

覆盖的现场问题：
- 确认接收报错但状态已变，刷新后场所准备结果对不上；
- 同一灾害两个片区，甲场所先到、乙场所准备暂未完成；
- 两个值班窗口重复提交；
- 确认中断后按原预警重试；
- 场所启用必须消费本场所的发布凭据；
- 解除预警收回未启用场所的授权，已启用场所保留原记录。
"""
from __future__ import annotations

import threading
import unittest

from app.services import publication, service_for
from app.services.errors import ActionInterrupted
from app.store import store


class PublicationScenarioBase(unittest.TestCase):
    def setUp(self) -> None:
        store.reset()
        # 模拟一场暴雨只覆盖甲区（江岸区）。乙场所在江汉区，同灾害但不在发布范围内。
        warning = store.find("warning", 3)
        warning.update({
            "status": "草稿",
            "pending": True,
            "disaster_event_id": 3,
            "发布范围": "湖北省武汉市江岸区",
            "预警状态": "草稿",
            "接收确认": "待确认",
        })
        self.warning_service = service_for("warning")
        self.shelter_service = service_for("shelter")
        self.warning_id = 3
        self.jia = 5  # 江岸区全民健身中心（甲场所）
        self.yi = 6   # 江汉区青少年活动中心（乙场所）
        publication.simulate_receipt_loss(0)

    def confirm(self, warning_id: int | None = None):
        return self.warning_service.run_action(warning_id or self.warning_id, "确认接收")


class TestScopeAndCredentials(PublicationScenarioBase):
    def test_only_covered_shelter_receives_preparation(self):
        entry, message = self.confirm()
        self.assertIsNotNone(entry)
        self.assertIn("1个避难场所已进入待准备", message)
        self.assertEqual(store.find("shelter", self.jia)["status"], "待准备")
        self.assertEqual(store.find("shelter", self.yi)["status"], "草稿")
        self.assertIsNone(store.find("shelter", self.yi).get("credential_id"))

    def test_duplicate_confirm_keeps_single_credential(self):
        self.confirm()
        self.confirm()
        self.confirm()
        credentials = [c for c in store.credentials() if c["warning_id"] == self.warning_id]
        self.assertEqual(len(credentials), 1)
        self.assertEqual(credentials[0]["接收次数"], 3)
        self.assertEqual(credentials[0]["status"], "有效")

    def test_publication_reports_real_preparation_result(self):
        self.confirm()
        summary = publication.publication_overview()[0]
        self.assertEqual(summary["状态"], "有效")
        self.assertEqual([item["场所名称"] for item in summary["已准备场所"]],
                         ["江岸区全民健身中心（甲场所）"])
        readiness = {item["id"]: item for item in publication.shelter_readiness()}
        self.assertTrue(readiness[self.jia]["可否办理启用"])
        self.assertFalse(readiness[self.yi]["可否办理启用"])
        self.assertIn("WARN-HB-20260720-01", readiness[self.yi]["说明"])

    def test_duplicate_confirm_replays_preparation_for_each_shelter(self):
        """同灾害两个片区的场所逐个到位：先到的甲已准备，后到的乙重试时补上。"""
        self.assertEqual(self.confirm()[0]["status"], "已发布")
        self.assertEqual(store.find("shelter", self.jia)["status"], "待准备")
        # 乙场所此时准备条件仍未满足（同灾害、但发布范围不覆盖），保持原安排。
        self.assertEqual(store.find("shelter", self.yi)["status"], "草稿")
        # 扩大范围后重新确认接收：同一凭据补做乙场所的准备。
        store.find("warning", self.warning_id)["发布范围"] = "湖北省武汉市"
        entry, message = self.confirm()
        self.assertIsNotNone(entry)
        self.assertIn("2个避难场所已进入待准备", message)
        self.assertEqual(store.find("shelter", self.yi)["status"], "待准备")
        self.assertEqual(len(store.credentials()), 1)

    def test_uncovered_shelter_keeps_original_arrangement_when_activated(self):
        self.confirm()
        entry, message = self.shelter_service.run_action(self.yi, "确认准备")
        self.assertIsNone(entry)
        self.assertIn("未办理启用", message)
        self.assertIn("江汉区", message)
        self.assertEqual(store.find("shelter", self.yi)["status"], "草稿")


class TestInterruptedReceipt(PublicationScenarioBase):
    def test_receipt_loss_keeps_business_result_and_retry_recovers(self):
        publication.simulate_receipt_loss(1)
        with self.assertRaises(ActionInterrupted) as ctx:
            self.confirm()
        self.assertIn("请勿重新登记预警", ctx.exception.message)

        # 业务已经受理：预警已发布、凭据已生成、场所已进入待准备。
        self.assertEqual(store.find("warning", self.warning_id)["status"], "已发布")
        self.assertEqual(len(store.credentials()), 1)
        self.assertEqual(store.find("shelter", self.jia)["status"], "待准备")

        # 按原预警重试：找回同一份凭据，不新增预警或凭据。
        warning_count = len(store.rows("warning"))
        entry, message = self.confirm()
        self.assertIsNotNone(entry)
        self.assertIn("继续有效", message)
        self.assertEqual(len(store.rows("warning")), warning_count)
        self.assertEqual(len(store.credentials()), 1)

    def test_two_windows_submit_concurrently_keep_single_credential(self):
        results: list[str] = []
        errors: list[BaseException] = []

        def submit() -> None:
            try:
                _, message = self.confirm()
                results.append(message)
            except BaseException as exc:  # noqa: BLE001 - 测试里显式收集
                errors.append(exc)

        threads = [threading.Thread(target=submit) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertFalse(errors, f"并发提交不应报错：{errors}")
        self.assertEqual(len(store.credentials()), 1)
        self.assertEqual(store.credentials()[0]["接收次数"], 6)
        self.assertEqual(store.find("shelter", self.jia)["status"], "待准备")


class TestShelterActivation(PublicationScenarioBase):
    def test_activation_requires_effective_publication(self):
        # 尚未确认接收：场所不能启用，提示等待哪一条预警。
        entry, message = self.shelter_service.run_action(self.jia, "确认准备")
        self.assertIsNone(entry)
        self.assertIn("暂不能办理启用", message)
        self.assertEqual(store.activations(), [])

        self.confirm()
        entry, message = self.shelter_service.run_action(self.jia, "确认准备")
        self.assertEqual(entry["status"], "已启用")
        self.assertIn("消费发布凭据", message)
        self.assertIn("可开始接待", message)
        records = store.activations()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["shelter_id"], self.jia)
        self.assertEqual(records[0]["credential_id"], store.credentials()[0]["id"])

    def test_activation_is_idempotent(self):
        self.confirm()
        self.shelter_service.run_action(self.jia, "确认准备")
        first = store.find("shelter", self.jia)["启用记录编号"]
        entry, message = self.shelter_service.run_action(self.jia, "确认准备")
        self.assertIn("不再新增启用记录", message)
        self.assertEqual(store.find("shelter", self.jia)["启用记录编号"], first)
        self.assertEqual(len(store.activations()), 1)

    def test_activation_after_confirmation_recovered(self):
        publication.simulate_receipt_loss(1)
        with self.assertRaises(ActionInterrupted):
            self.confirm()
        # 中断后场所可以先看到准备结果与等待信息。
        readiness = {item["id"]: item for item in publication.shelter_readiness()}
        self.assertEqual(readiness[self.jia]["等待预警编号"], "WARN-HB-20260720-01")
        # 恢复接收后继续启用，只产生一份启用记录。
        self.confirm()
        self.shelter_service.run_action(self.jia, "确认准备")
        self.shelter_service.run_action(self.jia, "确认准备")
        self.assertEqual(len(store.activations()), 1)


class TestReceiptLossRace(PublicationScenarioBase):
    def test_shelter_can_finish_before_confirmation_retry(self):
        """回执中断期间场所已经办完启用：重试确认不能把它当成失败。"""
        publication.simulate_receipt_loss(1)
        with self.assertRaises(ActionInterrupted):
            self.confirm()
        # 场所值班看到准备结果后先办了启用。
        entry, _ = self.shelter_service.run_action(self.jia, "确认准备")
        self.assertEqual(entry["status"], "已启用")
        self.assertEqual(len(store.activations()), 1)

        # 值班员随后重试确认接收：找回凭据，不撤销场所启用。
        entry, message = self.confirm()
        self.assertEqual(entry["status"], "已发布")
        self.assertIn("继续有效", message)
        self.assertEqual(store.find("shelter", self.jia)["status"], "已启用")
        self.assertEqual(len(store.activations()), 1)

        # 解除预警后原启用记录仍在，可正常离场收尾。
        self.warning_service.run_action(self.warning_id, "解除预警")
        self.assertEqual(len(store.activations()), 1)
        self.assertIn("按原启用记录办离场与收尾", store.find("shelter", self.jia)["准备结果"])

    def test_concurrent_activation_keeps_one_record(self):
        self.confirm()
        results: list[str] = []

        def activate() -> None:
            entry, message = self.shelter_service.run_action(self.jia, "确认准备")
            results.append(message)

        threads = [threading.Thread(target=activate) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(store.activations()), 1)
        self.assertEqual(store.find("shelter", self.jia)["status"], "已启用")


class TestWarningRelease(PublicationScenarioBase):
    def test_release_revokes_pending_and_keeps_activated(self):
        self.confirm()
        self.shelter_service.run_action(self.jia, "确认准备")

        entry, message = self.warning_service.run_action(self.warning_id, "解除预警")
        self.assertEqual(entry["status"], "已解除")
        self.assertIn("保留原启用记录", message)

        # 甲场所已启用并接纳人员：状态和启用记录保留，可正常离场收尾。
        self.assertEqual(store.find("shelter", self.jia)["status"], "已启用")
        self.assertEqual(len(store.activations()), 1)
        record_no = store.activations()[0]["启用记录编号"]
        self.assertEqual(store.activations()[0]["status"], "已启用")

        # 未启用的场所不能再按失效凭据办理。
        entry, message = self.shelter_service.run_action(self.yi, "确认准备")
        self.assertIsNone(entry)
        self.assertIsNone(publication.active_credential(self.warning_id))

        # 已启用场所按原记录关闭收尾。
        self.shelter_service.run_action(self.jia, "关闭撤离")
        self.assertEqual(store.activations()[0]["启用记录编号"], record_no)
        self.assertEqual(store.activations()[0]["status"], "已关闭")
        self.assertIn("正常收尾", store.activations()[0]["办理结果"])

    def test_release_revokes_pending_preparation_authorization(self):
        self.confirm()
        self.assertEqual(store.find("shelter", self.jia)["status"], "待准备")
        self.warning_service.run_action(self.warning_id, "解除预警")
        shelter = store.find("shelter", self.jia)
        self.assertEqual(shelter["status"], "草稿")
        self.assertEqual(shelter["准备状态"], "准备授权已收回")
        # 保留引用便于追溯，但凭据已失效，不能再办理启用。
        self.assertEqual(publication.active_credential(self.warning_id), None)
        entry, message = self.shelter_service.run_action(self.jia, "确认准备")
        self.assertIsNone(entry)
        self.assertIn("不能继续办理启用", message)
        self.assertEqual(store.activations(), [])

    def test_release_does_not_touch_other_disaster_shelters(self):
        self.confirm()
        other = store.find("shelter", 1)  # 灾害1的已启用场所
        before = dict(other)
        self.warning_service.run_action(self.warning_id, "解除预警")
        self.assertEqual(other["status"], before["status"])
        self.assertEqual(other["warning_id"], before["warning_id"])


if __name__ == "__main__":
    unittest.main()
