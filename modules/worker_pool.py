import queue
import threading
from modules import state
from modules.tdcc_browser import get_driver, force_quit_driver


def _ensure_worker_driver(worker_id, get_driver_fn):
    """確保目前執行緒持有健康可用的 driver；若尚未開啟或已意外關閉則重啟。"""
    drv = state.driver
    if drv is not None:
        try:
            _ = drv.current_url
            return True
        except Exception:
            state.log_msg("瀏覽器意外關閉，正在重新啟動...")
            state.driver = None
    try:
        state.driver = get_driver_fn(worker_id=worker_id)
        return True
    except Exception as e:
        state.log_msg(f"瀏覽器啟動失敗，跳過此帳號: {e}")
        return False


def run_accounts_parallel(
    target_accounts,
    account_handler,
    max_workers=1,
    get_driver_fn=None,
    quit_driver_fn=None,
    on_login_timeout=None,
    degrade_threshold=2,
):
    """多帳號排程執行器（支援 1~3 Worker 並行 + 憑證序列鎖 + 異常自動降速退回單執行緒）。

    參數：
      - target_accounts: 帳號清單（dict list，含 id/name/login_type）
      - account_handler(acc): 單一帳號處理函式（內部透過 state.driver 操作自己的獨立瀏覽器）
      - max_workers: 期望並行數（1~3），會自動限制在 [1, min(3, len(target_accounts))]
      - get_driver_fn: 取得新瀏覽器實例的工廠函式，預設為 tdcc_browser.get_driver
      - quit_driver_fn: 關閉單一瀏覽器實例的函式，預設為 tdcc_browser.force_quit_driver
      - on_login_timeout(acc): 登入逾時時的額外紀錄回呼
      - degrade_threshold: 連續幾次失敗觸發自動降速退回單執行緒（預設 2）
    """
    accounts = [acc for acc in (target_accounts or []) if acc and acc.get("id")]
    if not accounts:
        return {"maintenance": False, "degraded": False, "processed": 0}

    drv_factory = get_driver_fn or get_driver
    drv_quitter = quit_driver_fn or force_quit_driver
    effective_workers = min(state.clamp_parallel_workers(max_workers), len(accounts))

    ctrl_lock = threading.Lock()
    ctrl = {
        "maintenance": False,
        "degraded": False,
        "consecutive_errors": 0,
        "processed": 0,
    }

    def _record_error_and_check_degrade():
        with ctrl_lock:
            ctrl["consecutive_errors"] += 1
            if (
                effective_workers > 1
                and not ctrl["degraded"]
                and ctrl["consecutive_errors"] >= max(1, int(degrade_threshold))
            ):
                ctrl["degraded"] = True
                state.active_parallel_workers = 1
                state.log_msg(
                    "⚠️ 偵測到連續異常，為避免觸發網站限流，自動降速退回單執行緒序列模式。"
                )

    def _run_single_account(acc, worker_id):
        user_id = acc["id"]
        if not _ensure_worker_driver(worker_id, drv_factory):
            _record_error_and_check_degrade()
            return

        try:
            account_handler(acc)
            with ctrl_lock:
                ctrl["consecutive_errors"] = 0
                ctrl["processed"] += 1
        except state.SystemMaintenanceError:
            state.log_msg("!!! 系統維護中，暫停任務 !!!")
            with ctrl_lock:
                ctrl["maintenance"] = True
        except state.LoginTimeoutError:
            state.log_msg("登入逾時或憑證卡死，將重啟瀏覽器...")
            if on_login_timeout is not None:
                try:
                    on_login_timeout(acc)
                except Exception:
                    pass
            drv_quitter(state.driver)
            state.driver = None
            _record_error_and_check_degrade()
        except Exception as e:
            state.log_msg(f"帳號 {user_id} 執行遇到狀況: {e}")
            drv_quitter(state.driver)
            state.driver = None
            _record_error_and_check_degrade()

    state.active_parallel_workers = effective_workers
    try:
        # 單執行緒模式：直接於呼叫執行緒執行，零額外執行緒開銷與完全相容既有日誌格式
        if effective_workers == 1:
            state.set_worker_tag("")
            try:
                for acc in accounts:
                    if ctrl["maintenance"]:
                        break
                    _run_single_account(acc, worker_id=None)
            finally:
                drv_quitter(state.driver)
                state.driver = None
            return {
                "maintenance": ctrl["maintenance"],
                "degraded": ctrl["degraded"],
                "processed": ctrl["processed"],
            }

        # 多 Worker 並行模式
        state.log_msg(
            f"🚀 啟動多帳號並行模式：共 {len(accounts)} 個帳號，啟用 {effective_workers} 個獨立瀏覽器 Worker（序列登入鎖保護中）"
        )
        task_queue = queue.Queue()
        for acc in accounts:
            task_queue.put(acc)

        def _worker_loop(worker_id):
            state.set_worker_tag(f"W{worker_id}")
            try:
                while True:
                    with ctrl_lock:
                        if ctrl["maintenance"]:
                            break
                        if ctrl["degraded"] and worker_id > 1:
                            state.log_msg("已降速為單執行緒模式，本 Worker 結束並釋放瀏覽器。")
                            break
                    try:
                        acc = task_queue.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        _run_single_account(acc, worker_id=worker_id)
                    finally:
                        task_queue.task_done()
            finally:
                drv_quitter(state.driver)
                state.driver = None
                state.set_worker_tag("")

        threads = []
        for wid in range(1, effective_workers + 1):
            t = threading.Thread(target=_worker_loop, args=(wid,), daemon=True, name=f"AutoVote-W{wid}")
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        return {
            "maintenance": ctrl["maintenance"],
            "degraded": ctrl["degraded"],
            "processed": ctrl["processed"],
        }
    finally:
        state.active_parallel_workers = 1
