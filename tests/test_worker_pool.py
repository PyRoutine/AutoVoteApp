import os
import sys
import time
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from modules import state, storage, tdcc_browser, worker_pool


class FakeProcess:
    def __init__(self, pid, alive=False):
        self.pid = pid
        self._alive = alive

    def poll(self):
        return None if self._alive else 0


class FakeService:
    def __init__(self, pid, alive=False):
        self.process = FakeProcess(pid, alive=alive)


class FakeDriver:
    def __init__(self, name="drv", pid=1000, profile_dir=None, quit_raises=False, alive_after_quit=False):
        self.name = name
        self.current_url = "https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html"
        self.service = FakeService(pid, alive=alive_after_quit)
        self._autovote_service_pid = pid
        self._autovote_profile_dir = profile_dir
        self._quit_raises = quit_raises
        self.quit_called = False

    def quit(self):
        self.quit_called = True
        if self._quit_raises:
            raise RuntimeError("driver hung")


class WorkerPoolAndIsolationTests(unittest.TestCase):
    def setUp(self):
        state.session_results = {}
        state.user_name_map = {}
        state.execution_logs = []
        state.session_egift_count = 0
        state.active_parallel_workers = 1
        state.driver = None
        state.set_worker_tag("")

    def tearDown(self):
        state.driver = None
        state.active_parallel_workers = 1
        state.set_worker_tag("")

    def test_01_thread_local_driver_isolation(self):
        """不同 Worker 執行緒存取 state.driver 完全隔離，互不覆蓋。"""
        observed = {}
        barrier = threading.Barrier(3)

        def _worker(wid):
            state.set_worker_tag(f"W{wid}")
            drv = FakeDriver(name=f"drv-{wid}", pid=2000 + wid)
            state.driver = drv
            barrier.wait()
            time.sleep(0.02)
            observed[wid] = state.driver.name
            state.driver = None
            state.set_worker_tag("")

        threads = [threading.Thread(target=_worker, args=(i,)) for i in (1, 2, 3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(observed, {1: "drv-1", 2: "drv-2", 3: "drv-3"})
        self.assertIsNone(state.driver)

    def test_02_force_quit_driver_pid_only_and_cleanup_profile(self):
        """force_quit_driver 僅清理該實例 PID 與暫存 Profile，絕不呼叫全域 taskkill msedge.exe。"""
        tmp_profile = tempfile.mkdtemp(prefix="autovote_test_profile_")
        self.assertTrue(os.path.isdir(tmp_profile))
        drv = FakeDriver(name="hung-drv", pid=98765, profile_dir=tmp_profile, quit_raises=True)

        killed_pids = []
        with patch.object(tdcc_browser, "_kill_process_tree_by_pid", side_effect=lambda p: killed_pids.append(p)):
            tdcc_browser.force_quit_driver(drv)

        self.assertTrue(drv.quit_called)
        self.assertEqual(killed_pids, [98765])
        self.assertFalse(os.path.exists(tmp_profile))

        # 正常 quit 成功且行程已結束時不需呼叫 kill
        tmp_profile2 = tempfile.mkdtemp(prefix="autovote_test_profile2_")
        drv2 = FakeDriver(name="ok-drv", pid=98766, profile_dir=tmp_profile2, quit_raises=False, alive_after_quit=False)
        killed_pids2 = []
        with patch.object(tdcc_browser, "_kill_process_tree_by_pid", side_effect=lambda p: killed_pids2.append(p)):
            tdcc_browser.force_quit_driver(drv2)
        self.assertTrue(drv2.quit_called)
        self.assertEqual(killed_pids2, [])
        self.assertFalse(os.path.exists(tmp_profile2))

    def test_03_cert_lock_serializes_login_while_work_runs_in_parallel(self):
        """多帳號並行時：登入區段嚴格序列互斥（併發=1），登入後作業確實並行（併發>=2）且結果無競態。"""
        accounts = [
            {"id": f"A10000000{i}", "name": f"用戶{i}", "login_type": "券商網路下單憑證"}
            for i in range(1, 5)
        ]

        login_active = [0]
        login_max_concurrent = [0]
        work_active = [0]
        work_max_concurrent = [0]
        metric_lock = threading.Lock()
        quit_drivers = []

        def _fake_get_driver(worker_id=None):
            return FakeDriver(name=f"drv-w{worker_id}", pid=3000 + (worker_id or 0))

        def _fake_quit_driver(drv):
            if drv is not None:
                quit_drivers.append(drv.name)

        def _handler(acc):
            uid = acc["id"]
            with state.cert_lock:
                with metric_lock:
                    login_active[0] += 1
                    login_max_concurrent[0] = max(login_max_concurrent[0], login_active[0])
                time.sleep(0.03)
                with metric_lock:
                    login_active[0] -= 1

            # 鎖外並行作業（模擬投票＋截圖）
            with metric_lock:
                work_active[0] += 1
                work_max_concurrent[0] = max(work_max_concurrent[0], work_active[0])
            time.sleep(0.08)
            state.append_session_result(uid, "success", "2330 台積電")
            state.append_session_result(uid, "success_screenshot", "2330 台積電")
            state.increment_egift_count(1)
            with metric_lock:
                work_active[0] -= 1

        summary = worker_pool.run_accounts_parallel(
            accounts,
            _handler,
            max_workers=2,
            get_driver_fn=_fake_get_driver,
            quit_driver_fn=_fake_quit_driver,
        )

        self.assertFalse(summary["maintenance"])
        self.assertFalse(summary["degraded"])
        self.assertEqual(summary["processed"], 4)
        self.assertEqual(login_max_concurrent[0], 1, "憑證登入區段不得超過 1 個併發")
        self.assertGreaterEqual(work_max_concurrent[0], 2, "鎖外作業階段應確實有 >=2 個 Worker 並行")
        self.assertEqual(len(state.session_results), 4)
        self.assertEqual(state.session_egift_count, 4)
        self.assertEqual(len(quit_drivers), 2, "2 個 Worker 結束後皆應關閉各自瀏覽器")
        self.assertEqual(state.active_parallel_workers, 1, "任務結束後應恢復為 1")

    def test_04_auto_degrade_to_serial_on_consecutive_timeouts(self):
        """連續發生 2 次登入逾時時，應自動降速退回單執行緒，額外 Worker 主動結束並由 W1 跑完剩餘帳號。"""
        accounts = [
            {"id": f"B10000000{i}", "name": f"用戶{i}", "login_type": "券商網路下單憑證"}
            for i in range(1, 9)
        ]
        timeout_ids = {"B100000001", "B100000002"}
        timeout_logged = []
        dispatched_after_degrade_tags = []

        def _fake_get_driver(worker_id=None):
            return FakeDriver(name=f"drv-w{worker_id}", pid=4000 + (worker_id or 0))

        def _handler(acc):
            uid = acc["id"]
            started_after_degrade = (state.active_parallel_workers == 1)
            if uid in timeout_ids:
                time.sleep(0.01)
                raise state.LoginTimeoutError("Timeout")
            if started_after_degrade:
                dispatched_after_degrade_tags.append(state.get_worker_tag())
            time.sleep(0.04)
            state.append_session_result(uid, "success", "0050")

        summary = worker_pool.run_accounts_parallel(
            accounts,
            _handler,
            max_workers=3,
            get_driver_fn=_fake_get_driver,
            quit_driver_fn=lambda d: None,
            on_login_timeout=lambda acc: timeout_logged.append(acc["id"]),
            degrade_threshold=2,
        )

        self.assertTrue(summary["degraded"])
        self.assertEqual(set(timeout_logged), timeout_ids)
        self.assertEqual(summary["processed"], 6)
        self.assertGreater(len(dispatched_after_degrade_tags), 0, "降速後應仍有剩餘帳號由 W1 接手處理")
        for tag in dispatched_after_degrade_tags:
            self.assertEqual(tag, "W1")

    def test_05_system_maintenance_stops_remaining_accounts(self):
        """任一 Worker 偵測到系統維護時，應立刻停止派發剩餘帳號。"""
        accounts = [
            {"id": f"C10000000{i}", "name": f"用戶{i}", "login_type": "券商網路下單憑證"}
            for i in range(1, 6)
        ]
        seen = []

        def _handler(acc):
            seen.append(acc["id"])
            if acc["id"] == "C100000001":
                raise state.SystemMaintenanceError("Maintenance")
            time.sleep(0.05)

        summary = worker_pool.run_accounts_parallel(
            accounts,
            _handler,
            max_workers=2,
            get_driver_fn=lambda worker_id=None: FakeDriver(),
            quit_driver_fn=lambda d: None,
        )

        self.assertTrue(summary["maintenance"])
        self.assertLess(len(seen), len(accounts), "觸發系統維護後不應再派發全部剩餘帳號")

    def test_06_parallel_workers_config_roundtrip_and_clamp(self):
        """parallel_workers 設定檔來回讀寫與邊界夾限 [1, 3] 正確。"""
        self.assertEqual(state.clamp_parallel_workers(0), 1)
        self.assertEqual(state.clamp_parallel_workers(2), 2)
        self.assertEqual(state.clamp_parallel_workers(99), 3)
        self.assertEqual(state.clamp_parallel_workers("invalid"), 1)

        orig_dir = state.CONFIG_DIR
        orig_pw = state.parallel_workers
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                state.CONFIG_DIR = tmpdir
                state.parallel_workers = 2
                storage.save_config_to_disk()
                state.parallel_workers = 1
                storage.load_config_from_disk()
                self.assertEqual(state.parallel_workers, 2)
        finally:
            state.CONFIG_DIR = orig_dir
            state.parallel_workers = orig_pw


if __name__ == "__main__":
    unittest.main(verbosity=2)
