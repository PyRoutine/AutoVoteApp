import os
import time
import shutil
import tempfile
import threading
import subprocess
import ctypes
from modules import state

_profiles_lock = threading.Lock()
_driver_profiles = {}  # id(drv) -> profile_dir
LOGIN_RELEASE_COOLDOWN_SEC = 0.8  # 多開並行時，登入釋放鎖前的錯開緩衝（降低網站限流風險）

# 僅封鎖非必要第三方追蹤/廣告與影音資源，確保 TDCC 版面與本機憑證元件通訊不受影響
_CDP_BLOCKED_URLS = (
    "*://*.google-analytics.com/*",
    "*://*.googletagmanager.com/*",
    "*://*.doubleclick.net/*",
    "*://*.googlesyndication.com/*",
    "*://*.googleadservices.com/*",
    "*://*.facebook.net/*",
    "*://*.facebook.com/tr*",
    "*://*.hotjar.com/*",
    "*://*.clarity.ms/*",
    "*.mp4",
    "*.webm",
    "*.mp3",
    "*.wav",
    "*.avi",
    "*.mov",
)


def _enable_cdp_resource_blocking(drv):
    """透過 CDP 阻擋非必要靜態資源（第三方追蹤/廣告/影音），僅於登入完成後啟用，確保憑證簽章通訊完全不受影響。"""
    if not getattr(state, "enable_cdp_block", True):
        return
    try:
        drv.execute_cdp_cmd("Network.enable", {})
        drv.execute_cdp_cmd("Network.setBlockedURLs", {"urls": list(_CDP_BLOCKED_URLS)})
    except Exception:
        pass


def _disable_cdp_resource_blocking(drv):
    """登入前關閉 CDP 資源阻擋，確保券商憑證／自然人憑證簽章流程使用完全原生的網路堆疊。"""
    try:
        drv.execute_cdp_cmd("Network.setBlockedURLs", {"urls": []})
        drv.execute_cdp_cmd("Network.disable", {})
    except Exception:
        pass


def _extract_driver_pid(driver_instance):
    if driver_instance is None:
        return None
    pid = getattr(driver_instance, "_autovote_service_pid", None)
    if pid:
        return pid
    try:
        proc = getattr(getattr(driver_instance, "service", None), "process", None)
        if proc is not None and getattr(proc, "pid", None):
            return proc.pid
    except Exception:
        pass
    return None


def _cleanup_profile_dir(profile_dir):
    if not profile_dir:
        return
    for _ in range(3):
        if not os.path.exists(profile_dir):
            return
        try:
            shutil.rmtree(profile_dir, ignore_errors=False)
            return
        except Exception:
            time.sleep(0.2)
    try:
        shutil.rmtree(profile_dir, ignore_errors=True)
    except Exception:
        pass


def _kill_process_tree_by_pid(pid):
    """僅針對指定 driver PID 及其子行程精準終止，絕不誤殺其他 Worker 或使用者自己的 Edge。"""
    if not pid:
        return
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/PID", str(int(pid)), "/T"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=8,
            )
        else:
            os.kill(int(pid), 9)
    except Exception:
        pass


def force_quit_driver(driver_instance=None):
    """安全關閉單一瀏覽器實例：優先 driver.quit()，僅於異常卡死時依該實例 PID 精準清理並移除暫存 Profile。"""
    target = driver_instance if driver_instance is not None else state.driver
    if target is None:
        return

    service_pid = _extract_driver_pid(target)
    profile_dir = getattr(target, "_autovote_profile_dir", None)
    with _profiles_lock:
        mapped_dir = _driver_profiles.pop(id(target), None)
        if not profile_dir:
            profile_dir = mapped_dir

    quit_done = threading.Event()
    quit_failed = [False]

    def _do_quit():
        try:
            target.quit()
        except Exception:
            quit_failed[0] = True
        finally:
            quit_done.set()

    t = threading.Thread(target=_do_quit, daemon=True)
    t.start()
    finished = quit_done.wait(timeout=5.0)

    if (not finished) or quit_failed[0]:
        _kill_process_tree_by_pid(service_pid)
    elif service_pid:
        # 若 service process 仍存活，精準補清該 PID（不動其他 Edge）
        try:
            proc = getattr(getattr(target, "service", None), "process", None)
            if proc is not None and proc.poll() is None:
                _kill_process_tree_by_pid(service_pid)
        except Exception:
            pass

    _cleanup_profile_dir(profile_dir)


def get_driver(worker_id=None):
    state.ensure_selenium()
    edge_options = state.Options()
    edge_options.page_load_strategy = 'eager'
    edge_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    edge_options.add_experimental_option('useAutomationExtension', False)

    # 每個實例使用獨立暫存 Profile，確保 Cookie / Session / Cache 100% 隔離
    tag = f"w{worker_id}" if worker_id is not None else "single"
    profile_dir = tempfile.mkdtemp(prefix=f"autovote_edge_{tag}_")
    edge_options.add_argument(f"--user-data-dir={profile_dir}")
    edge_options.add_argument("--no-first-run")
    edge_options.add_argument("--no-default-browser-check")

    edge_options.add_argument("--disable-infobars")
    edge_options.add_argument("--disable-notifications")
    edge_options.add_argument("--disable-gpu")
    edge_options.add_argument("--force-device-scale-factor=1")
    edge_options.add_argument("--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,IsolateOrigins,site-per-process")
    edge_options.add_argument("--disable-web-security")
    edge_options.add_argument("--allow-running-insecure-content")
    edge_options.add_argument("--allow-insecure-localhost")
    edge_options.add_argument("--ignore-certificate-errors")
    edge_options.add_argument("--remote-allow-origins=*")
    prefs = {
        "profile.default_content_setting_values.notifications": 2,
        "profile.managed_default_content_settings.insecure_private_network_requests": 1,
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
    }
    edge_options.add_experimental_option("prefs", prefs)
    try:
        drv = state.webdriver.Edge(options=edge_options)
        drv._autovote_profile_dir = profile_dir
        try:
            proc = getattr(getattr(drv, "service", None), "process", None)
            drv._autovote_service_pid = proc.pid if proc is not None else None
        except Exception:
            drv._autovote_service_pid = None
        with _profiles_lock:
            _driver_profiles[id(drv)] = profile_dir

        try:
            screen_w = ctypes.windll.user32.GetSystemMetrics(0)
            screen_h = ctypes.windll.user32.GetSystemMetrics(1)
            cascade_idx = max(0, (int(worker_id) - 1)) if worker_id is not None else 0
            offset_x = cascade_idx * 48
            offset_y = cascade_idx * 36

            if screen_w > 1600:
                drv.set_window_position(min(offset_x, max(0, screen_w - 1550)), min(offset_y, max(0, screen_h - 1000)))
                drv.set_window_size(1550, 1000)
            else:
                target_w = int(screen_w * 0.9)
                target_h = int(screen_h * 0.9)
                pos_x = min(int((screen_w - target_w) / 6) + offset_x, max(0, screen_w - target_w))
                pos_y = min(int((screen_h - target_h) / 5) + offset_y, max(0, screen_h - target_h))
                drv.set_window_position(pos_x, pos_y)
                drv.set_window_size(target_w, target_h)
        except Exception:
            drv.maximize_window()

        try:
            drv.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
                "width": 1550,
                "height": 1000,
                "deviceScaleFactor": 1,
                "mobile": False,
            })
        except Exception:
            pass

        return drv
    except Exception as e:
        _cleanup_profile_dir(profile_dir)
        state.log_msg(f"瀏覽器啟動遇到問題: {e}")
        raise e


def logout():
    try:
        if state.driver:
            state.log_msg("登出中，請稍候...")
            state.driver.get("https://stockservices.tdcc.com.tw/evote/logout.html")
            time.sleep(0.1)
    except Exception:
        pass


def close_tdcc_upload_tab_and_back(driver_instance, original_window=None, timeout=5):
    try:
        if not original_window:
            original_window = driver_instance.current_window_handle
    except Exception:
        original_window = None

    end_time = time.time() + timeout
    handled = False

    while time.time() < end_time:
        try:
            handles = driver_instance.window_handles[:]
        except Exception:
            break

        for handle in handles:
            if handle == original_window:
                continue
            try:
                driver_instance.switch_to.window(handle)
            except Exception:
                continue

            try:
                current_url = driver_instance.current_url or ""
            except Exception:
                current_url = ""

            if "/TDCCWEB/upload/" in current_url:
                try:
                    driver_instance.close()
                except Exception:
                    pass
                handled = True
                break

        if handled:
            break
        time.sleep(0.2)

    try:
        handles = driver_instance.window_handles[:]
    except Exception:
        handles = []

    try:
        if original_window and original_window in handles:
            driver_instance.switch_to.window(original_window)
        elif handles:
            driver_instance.switch_to.window(handles[0])
    except Exception:
        pass


def pass_active_form():
    state.ensure_selenium()
    try:
        draw_hit = state.driver.execute_script("""
            var msg = document.getElementById('msgDialog');
            if (msg && msg.offsetParent !== null && (msg.innerText || '').indexOf('抽獎') !== -1) {
                return 'msgDialog';
            }
            var skip = document.getElementById('comfirmDialog_skipBtn');
            if (skip && skip.offsetParent !== null && (skip.innerText || '').indexOf('抽獎') !== -1) {
                return 'skipBtn';
            }
            return '';
        """)
    except Exception:
        draw_hit = ''

    if draw_hit == 'msgDialog':
        if state.join_draw:
            state.log_msg("🎉 偵測到抽獎視窗！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
            time.sleep(300)
            state.log_msg("⏳ 5 分鐘結束，關閉提示繼續自動流程...")
        try:
            state.driver.execute_script("var b = document.getElementById('msgDialog_okBtn'); if (b) b.click();")
        except Exception:
            pass
    elif draw_hit == 'skipBtn':
        if state.join_draw:
            state.log_msg("🎉 偵測到抽獎活動！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
            time.sleep(300)
            state.log_msg("⏳ 5 分鐘結束，點擊略過繼續自動流程...")
        try:
            state.driver.execute_script("var b = document.getElementById('comfirmDialog_skipBtn'); if (b) b.click();")
        except Exception:
            pass


_JS_DISMISS_POPUPS_STEP = """
function isVisible(el) {
    if (!el) return false;
    var style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    var rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}

var actions = [];

// 1. 通用系統確認按鈕
var okBtn = document.getElementById('comfirmDialog_okBtn');
if (isVisible(okBtn)) { okBtn.click(); actions.push('comfirmDialog_okBtn'); }

// 2. 抽獎/Email 專用略過按鈕
var skipBtn = document.getElementById('comfirmDialog_skipBtn');
if (isVisible(skipBtn)) { skipBtn.click(); actions.push('comfirmDialog_skipBtn'); }

// 3. 找尋「略過」、「稍後」、「不參加」等文字按鈕
var textCandidates = document.querySelectorAll('button, a');
for (var i = 0; i < textCandidates.length; i++) {
    var el = textCandidates[i];
    if (!isVisible(el)) continue;
    var txt = (el.textContent || '').trim();
    if ((el.tagName === 'BUTTON' && (txt.indexOf('略過') !== -1 || txt.indexOf('稍後') !== -1 || txt.indexOf('不參加') !== -1)) ||
        (el.tagName === 'A' && (txt.indexOf('略過') !== -1 || txt.indexOf('稍後') !== -1))) {
        el.click();
        actions.push('text_skip');
        break;
    }
}

// 4. 檢查是否需要先點開同意條款連結（回傳給 Python 處理新分頁關閉）
var agreeLink = document.getElementById('agreeLink');
var needAgreeLink = isVisible(agreeLink);

// 5. 同意條款打勾與同意按鈕（若還沒點過 agreeLink 也先回報）
if (!needAgreeLink) {
    var agreeTerms = document.getElementById('agreeTerms');
    if (isVisible(agreeTerms) && !agreeTerms.checked) {
        agreeTerms.click();
        actions.push('agreeTerms');
    }
    var agreeBtn = document.querySelector('a.btnAgree.btn-style.btn-b.btn-lg');
    if (isVisible(agreeBtn)) {
        agreeBtn.click();
        actions.push('agreeBtn');
    }
}

// 6. 其他 btn1
var btn1 = document.querySelector('[name="btn1"]');
if (isVisible(btn1)) {
    btn1.click();
    actions.push('btn1');
}

return { actions: actions, needAgreeLink: needAgreeLink };
"""


def _cleanup_post_login_popups(max_rounds=3):
    """單次 JS 快速清理登入後雜項彈窗，無彈窗時立刻返回不空等。"""
    agree_link_handled = False
    for _ in range(max_rounds):
        try:
            res = state.driver.execute_script(_JS_DISMISS_POPUPS_STEP) or {}
        except Exception:
            break

        actions = res.get("actions") or []
        need_agree_link = bool(res.get("needAgreeLink")) and not agree_link_handled

        if need_agree_link:
            try:
                agree_link = state.driver.find_element(state.By.CSS_SELECTOR, 'a[id="agreeLink"]')
                if agree_link.is_displayed():
                    original_window = state.driver.current_window_handle
                    old_handles = set(state.driver.window_handles)
                    agree_link.click()
                    for _ in range(20):
                        try:
                            if len(set(state.driver.window_handles) - old_handles) > 0:
                                break
                        except Exception:
                            pass
                        time.sleep(0.1)
                    close_tdcc_upload_tab_and_back(state.driver, original_window=original_window, timeout=5)
                    agree_link_handled = True
                    # 點完條款連結後立刻勾選並按同意
                    state.driver.execute_script("""
                        var t = document.getElementById('agreeTerms');
                        if (t && !t.checked) t.click();
                        var b = document.querySelector('a.btnAgree.btn-style.btn-b.btn-lg');
                        if (b) b.click();
                    """)
                    time.sleep(0.2)
                    continue
            except Exception:
                pass

        if not actions:
            break
        time.sleep(0.2)


def _auto_login_locked_core(user_ID, current_login_type="券商網路下單憑證"):
    """需於憑證互斥鎖內執行的核心登入流程（從開啟登入頁到憑證驗證跳轉成功）。"""
    state.ensure_selenium()
    state.log_msg(f"正在為您登入帳號: {user_ID} ({current_login_type})")

    # 登入前確保關閉 CDP 網路阻擋，避免任何干擾本機憑證元件簽章的風險
    _disable_cdp_resource_blocking(state.driver)

    poll_wait = 0.25
    try:
        state.driver.set_page_load_timeout(30)
        state.driver.set_script_timeout(30)
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    try:
        state.driver.get("https://stockservices.tdcc.com.tw/evote/login/shareholder.html")
    except Exception:
        pass

    # 等待登入頁與憑證簽章腳本完整載入 (readyState === 'complete')，避免 eager 過早點擊導致憑證簽章卡死
    input_timeout = max(5.0, 10.0 * state.vote_speed)
    start_wait = time.time()
    while time.time() - start_wait < input_timeout:
        try:
            page_state = state.driver.execute_script("""
                function isVisible(el) {
                    if (!el) return false;
                    var s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden') return false;
                    var r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                }
                var closed = '';
                var msgBtn = document.getElementById('msgDialog_okBtn');
                if (isVisible(msgBtn)) { msgBtn.click(); closed = 'msg'; }
                var robotBtn = document.querySelector('button[onclick="$.modal.close();return false;"]');
                if (isVisible(robotBtn)) { robotBtn.click(); closed = closed || 'robot'; }
                var idInput = document.querySelector('[name="pageIdNo"]');
                var loginBtn = document.getElementById('loginBtn');
                return {
                    closed: closed,
                    ready: document.readyState === 'complete',
                    hasInput: isVisible(idInput) && isVisible(loginBtn)
                };
            """) or {}
            if page_state.get("closed") == "msg":
                state.log_msg("首頁偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                time.sleep(0.1)
            elif page_state.get("closed") == "robot":
                state.log_msg("首頁偵測到機器人驗證/系統提示，嘗試關閉...")
                time.sleep(0.1)

            if page_state.get("ready") and page_state.get("hasInput"):
                id_el = state.driver.find_element(state.By.NAME, "pageIdNo")
                id_el.clear()
                id_el.send_keys(user_ID)
                break
        except Exception:
            pass
        time.sleep(0.1)

    try:
        state.log_msg(f"選擇登入方式: {current_login_type}")
        state.driver.find_element(state.By.NAME, "caType").send_keys(current_login_type)
    except Exception:
        pass

    time.sleep(0.15)
    try:
        state.driver.find_element(state.By.ID, 'loginBtn').click()
    except Exception:
        pass

    is_mobile_or_natural = False
    if current_login_type == "券商網路下單憑證":
        HARD_TIMEOUT_SECONDS = 20.0
        state.log_msg("等待券商憑證驗證 (限時20秒)...")
    else:
        is_mobile_or_natural = True
        HARD_TIMEOUT_SECONDS = 120.0
        state.log_msg(f"等待{current_login_type} (請注意手機/插卡，限時2分鐘)...")

    login_start_time = time.time()

    while True:
        if time.time() - login_start_time > HARD_TIMEOUT_SECONDS:
            state.log_msg(f"登入超時 (超過{int(HARD_TIMEOUT_SECONDS)}秒)，強制換下一個。")
            raise state.LoginTimeoutError("Timeout")

        time.sleep(poll_wait)

        # 1. 立即檢查原生 Alert（不等待 1 秒）
        try:
            alert = state.driver.switch_to.alert
            state.log_msg("偵測到網頁訊息，嘗試關閉...")
            alert.accept()
            raise state.LoginTimeoutError("Cert Error Alert")
        except state.LoginTimeoutError:
            raise
        except Exception:
            pass

        # 2. 檢查是否已登入跳轉
        try:
            current_url = state.driver.current_url or ""
            login_success = (
                ("tc_estock_welshas" in current_url)
                if is_mobile_or_natural
                else ("login/shareholder" not in current_url and current_url != "")
            )
            if login_success:
                return
        except Exception:
            pass

        # 3. 單次 JS 檢查系統維護與機器人驗證彈窗（若正在「憑證簽章中」則不干擾簽章對話框）
        try:
            status = state.driver.execute_script("""
                function isVisible(el) {
                    if (!el) return false;
                    var s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden') return false;
                    var r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                }
                var bodyTxt = document.body ? (document.body.innerText || '') : '';
                if (bodyTxt.indexOf('系統維護中') !== -1) {
                    return { maintenance: true };
                }
                if (bodyTxt.indexOf('憑證簽章中') !== -1) {
                    return { maintenance: false, signing: true };
                }
                var ret = { maintenance: false, relogin: '' };
                // 重複登入或前次未正常登出提示框 (comfirmDialog_okBtn) -> 點擊確認直接接管登入，不再重按 loginBtn
                var confirmOk = document.getElementById('comfirmDialog_okBtn');
                if (isVisible(confirmOk)) {
                    confirmOk.click();
                    ret.relogin = 'dup_login';
                    return ret;
                }
                if (bodyTxt.indexOf('重複登入') !== -1 || bodyTxt.indexOf('未能正常登出') !== -1) {
                    var btns = document.querySelectorAll('button, a');
                    for (var i = 0; i < btns.length; i++) {
                        var t = (btns[i].textContent || '').trim();
                        if ((t === '確認' || t === '確定') && isVisible(btns[i])) {
                            btns[i].click();
                            ret.relogin = 'dup_login';
                            return ret;
                        }
                    }
                }
                var msgBtn = document.getElementById('msgDialog_okBtn');
                if (isVisible(msgBtn)) {
                    msgBtn.click();
                    ret.relogin = 'msg';
                }
                var robotBtn = document.querySelector('button[onclick="$.modal.close();return false;"]');
                if (isVisible(robotBtn)) {
                    robotBtn.click();
                    ret.relogin = ret.relogin || 'robot';
                }
                if (ret.relogin) {
                    var lb = document.getElementById('loginBtn');
                    if (isVisible(lb)) { lb.click(); ret.reclicked = true; }
                }
                return ret;
            """) or {}

            if status.get("maintenance"):
                raise state.SystemMaintenanceError("System Maintenance")
            if status.get("signing"):
                continue
            if status.get("relogin") == "dup_login":
                state.log_msg("偵測到重複登入提示，已自動點擊『確認』接管連線...")
                time.sleep(0.3)
            elif status.get("relogin") == "msg":
                state.log_msg("登入期間偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                if status.get("reclicked"):
                    state.log_msg("已重新點擊登入按鈕")
            elif status.get("relogin") == "robot":
                state.log_msg("登入等待期間偵測到機器人驗證/系統提示，嘗試關閉...")
                if status.get("reclicked"):
                    state.log_msg("已重新點擊登入按鈕")
        except state.SystemMaintenanceError:
            raise
        except Exception:
            pass


def autoLogin(user_ID, current_login_type="券商網路下單憑證"):
    """執行登入：透過 state.cert_lock 確保同一時間僅一個帳號存取本機憑證元件；
    登入跳轉成功後立刻釋放鎖，讓其餘 Worker 開始登入，本 Worker 則於鎖外並行處理後續作業。
    """
    is_parallel = getattr(state, "active_parallel_workers", 1) > 1
    if is_parallel:
        state.log_msg(f"排隊等待憑證登入通道: {user_ID}...")
    with state.cert_lock:
        try:
            _auto_login_locked_core(user_ID, current_login_type=current_login_type)
        finally:
            # 多開並行時，釋放登入鎖前保留短暫錯開緩衝，避免同毫秒連發多筆登入請求
            if getattr(state, "active_parallel_workers", 1) > 1 and LOGIN_RELEASE_COOLDOWN_SEC > 0:
                time.sleep(LOGIN_RELEASE_COOLDOWN_SEC)

    # 登入成功後再啟用 CDP 靜態資源阻擋，完全不影響憑證簽章
    _enable_cdp_resource_blocking(state.driver)
    # 若跳轉到同意條款或彈窗頁，先快速清一次再進總表
    _cleanup_post_login_popups(max_rounds=3)
    try:
        if "tc_estock_welshas" not in (state.driver.current_url or ""):
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
        _cleanup_post_login_popups(max_rounds=2)
        state.driver.execute_script("document.body.style.zoom = '100%'")
    except Exception:
        pass
