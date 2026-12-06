import time
import subprocess
import ctypes
from modules import state


def force_quit_driver(driver_instance=None):
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run("taskkill /F /IM msedge.exe /T", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creation_flags)
        subprocess.run("taskkill /F /IM msedgedriver.exe /T", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creation_flags)
    except Exception:
        pass


def get_driver():
    state.ensure_selenium()
    edge_options = state.Options()
    edge_options.page_load_strategy = 'eager'
    edge_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    edge_options.add_experimental_option('useAutomationExtension', False)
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
        try:
            screen_w = ctypes.windll.user32.GetSystemMetrics(0)
            screen_h = ctypes.windll.user32.GetSystemMetrics(1)

            if screen_w > 1600:
                drv.set_window_position(0, 0)
                drv.set_window_size(1550, 1000)
            else:
                target_w = int(screen_w * 0.9)
                target_h = int(screen_h * 0.9)
                pos_x = int((screen_w - target_w) / 6)
                pos_y = int((screen_h - target_h) / 5)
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
        form_ = state.driver.find_element(state.By.ID, "msgDialog")
        if "抽獎" in form_.text:
            if state.join_draw:
                state.log_msg("🎉 偵測到抽獎視窗！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
                time.sleep(300)
                state.log_msg("⏳ 5 分鐘結束，關閉提示繼續自動流程...")
            try:
                state.driver.find_element(state.By.ID, "msgDialog_okBtn").click()
            except Exception:
                pass
    except Exception:
        pass

    try:
        form_btn = state.driver.find_element(state.By.ID, "comfirmDialog_skipBtn")
        if "抽獎" in form_btn.text:
            if state.join_draw:
                state.log_msg("🎉 偵測到抽獎活動！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
                time.sleep(300)
                state.log_msg("⏳ 5 分鐘結束，點擊略過繼續自動流程...")
            try:
                form_btn.click()
            except Exception:
                pass
    except Exception:
        pass


def autoLogin(user_ID, current_login_type="券商網路下單憑證"):
    state.ensure_selenium()
    state.log_msg(f"正在為您登入帳號: {user_ID} ({current_login_type})")

    base_wait = 0.1 * state.vote_speed
    try:
        state.driver.set_page_load_timeout(30)
        state.driver.set_script_timeout(30)
        state.driver.implicitly_wait(0.2)
    except Exception:
        pass

    try:
        state.driver.get("https://stockservices.tdcc.com.tw/evote/login/shareholder.html")
    except Exception:
        pass

    input_timeout = max(2.0, 10.0 * state.vote_speed)
    start_wait = time.time()
    while time.time() - start_wait < input_timeout:
        try:
            msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
            if msg_btns and msg_btns[0].is_displayed():
                state.log_msg("首頁偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                msg_btns[0].click()
                time.sleep(0.1)
        except Exception:
            pass

        try:
            robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
            if robot_close and robot_close[0].is_displayed():
                state.log_msg("首頁偵測到機器人驗證/系統提示，嘗試關閉...")
                robot_close[0].click()
                time.sleep(0.1)
        except Exception:
            pass

        try:
            state.driver.find_element(state.By.NAME, "pageIdNo").clear()
            state.driver.find_element(state.By.NAME, "pageIdNo").send_keys(user_ID)
            break
        except Exception:
            time.sleep(base_wait)

    try:
        state.log_msg(f"選擇登入方式: {current_login_type}")
        state.driver.find_element(state.By.NAME, "caType").send_keys(current_login_type)
    except Exception:
        pass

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

        time.sleep(base_wait * 0.5)

        try:
            msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
            if msg_btns and msg_btns[0].is_displayed():
                state.log_msg("登入期間偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                msg_btns[0].click()
                time.sleep(0.1)
                try:
                    state.driver.find_element(state.By.ID, 'loginBtn').click()  # 關閉後立刻再按一次登入
                    state.log_msg("已重新點擊登入按鈕")
                except Exception:
                    pass
        except Exception:
            pass

        try:
            robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
            if robot_close and robot_close[0].is_displayed():
                state.log_msg("登入等待期間偵測到機器人驗證/系統提示，嘗試關閉...")
                robot_close[0].click()
                time.sleep(0.1)
                try:
                    state.driver.find_element(state.By.ID, 'loginBtn').click()  # 關閉後立刻再按一次登入
                    state.log_msg("已重新點擊登入按鈕")
                except Exception:
                    pass
        except Exception:
            pass

        try:
            try:
                state.WebDriverWait(state.driver, 1).until(state.EC.alert_is_present())
                alert = state.driver.switch_to.alert
                state.log_msg("偵測到網頁訊息，嘗試關閉...")
                alert.accept()
                raise state.LoginTimeoutError("Cert Error Alert")
            except state.TimeoutException:
                pass
        except state.LoginTimeoutError:
            raise
        except Exception:
            pass

        try:
            current_url = state.driver.current_url
            login_success = False

            if is_mobile_or_natural:
                if "tc_estock_welshas" in current_url:
                    login_success = True
            else:
                if "login/shareholder" not in current_url:
                    login_success = True

            if login_success:
                if "tc_estock_welshas" not in current_url:
                    state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

                try:
                    state.driver.execute_script("document.body.style.zoom = '100%'")
                except Exception:
                    pass
                break
        except Exception:
            pass

        try:
            if "系統維護中" in state.driver.find_element(state.By.TAG_NAME, 'body').text:
                raise state.SystemMaintenanceError("System Maintenance")
        except state.SystemMaintenanceError:
            raise
        except Exception:
            pass

        # ------------------- 登入後的雜項彈窗清理 (包含Email抽獎、同意條款等) -------------------
        for _ in range(3):  # 循環3次，對付連續跳出的多重彈窗
            # 1. 通用系統確認按鈕
            try:
                btn = state.driver.find_element(state.By.ID, "comfirmDialog_okBtn")
                if btn.is_displayed():
                    btn.click()
                    time.sleep(0.5)
            except Exception:
                pass

            # 2. 抽獎/Email 專用略過按鈕
            try:
                skip_btn = state.driver.find_element(state.By.ID, "comfirmDialog_skipBtn")
                if skip_btn.is_displayed():
                    skip_btn.click()
                    time.sleep(0.5)
            except Exception:
                pass

            # 3. 找尋「略過」、「稍後」、「不參加」等文字按鈕 (對付各種 Email 填寫變化)
            try:
                text_btns = state.driver.find_elements(
                    state.By.XPATH,
                    "//button[contains(text(),'略過')] | //button[contains(text(),'稍後')] | //button[contains(text(),'不參加')] | //a[contains(text(),'略過')] | //a[contains(text(),'稍後')]",
                )
                for tb in text_btns:
                    if tb.is_displayed():
                        tb.click()
                        time.sleep(0.5)
                        break
            except Exception:
                pass

            # 4. 同意條款流程 (閱讀條款 -> 打勾 -> 同意)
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
                        time.sleep(0.2)
                    close_tdcc_upload_tab_and_back(state.driver, original_window=original_window, timeout=5)
                    time.sleep(0.5)
            except Exception:
                pass

            try:
                agree_terms = state.driver.find_element(state.By.CSS_SELECTOR, 'input[id="agreeTerms"]')
                if agree_terms.is_displayed() and not agree_terms.is_selected():
                    agree_terms.click()
                    time.sleep(0.5)
            except Exception:
                pass

            try:
                agree_btn = state.driver.find_element(state.By.CSS_SELECTOR, 'a[class="btnAgree btn-style btn-b btn-lg"]')
                if agree_btn.is_displayed():
                    agree_btn.click()
                    time.sleep(0.5)
            except Exception:
                pass

            # 5. 其他莫名其妙的 btn1
            try:
                btn1 = state.driver.find_element(state.By.NAME, 'btn1')
                if btn1.is_displayed():
                    btn1.click()
                    time.sleep(0.5)
            except Exception:
                pass
