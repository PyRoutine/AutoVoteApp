import time
import ctypes
import threading
from ctypes import wintypes
from modules import state
from modules.tdcc_browser import pass_active_form


def _find_cert_dialog_hwnd():
    """快速用 Win32 EnumWindows 尋找可見的『請挑選您的憑證』對話框 HWND（無視窗時 <1ms，不觸發 COM）。"""
    user32 = ctypes.windll.user32
    found_hwnd = [0]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if "憑證" in title and ("挑選" in title or "選擇" in title):
                    found_hwnd[0] = hwnd
                    return False
        return True

    try:
        user32.EnumWindows(_cb, 0)
    except Exception:
        return 0
    return found_hwnd[0]


def _auto_select_cert_dialog(user_id):
    """使用 Win32 EnumWindows + Windows UI Automation 偵測『請挑選您的憑證』原生對話框，
    自動比對『憑證持有人』欄位中的 user_id，選中該筆憑證並點擊『確定』。
    回傳值：
      'selected'  -> 已自動選取並按下確定
      'not_found' -> 偵測到對話框，但清單中無符合 user_id 的憑證
      None        -> 目前畫面上沒有憑證選擇對話框
    """
    if not user_id:
        return None
    target_id = str(user_id).strip().upper()
    if not target_id:
        return None

    hwnd = _find_cert_dialog_hwnd()
    if not hwnd:
        return None

    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        comtypes.client.gen_dir = None  # 純記憶體載入，PyInstaller --onefile 安全
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia_mod.IUIAutomation,
        )
        cert_win = uia.ElementFromHandle(hwnd)
        if cert_win is None:
            return None

        # 尋找 SysListView32 內的 ListItem (50007) 或 DataItem (50029)
        items = cert_win.FindAll(4, uia.CreatePropertyCondition(30003, 50007))
        if items.Length == 0:
            items = cert_win.FindAll(4, uia.CreatePropertyCondition(30003, 50029))

        matched_item = None
        true_cond = uia.CreateTrueCondition()
        for i in range(items.Length):
            it = items.GetElement(i)
            it_name = (it.CurrentName or "").upper()
            matched = target_id in it_name
            if not matched:
                subs = it.FindAll(4, true_cond)
                for j in range(subs.Length):
                    if target_id in (subs.GetElement(j).CurrentName or "").upper():
                        matched = True
                        break
            if matched:
                matched_item = it
                break

        if matched_item is None:
            return "not_found"

        # 1. 選取該筆憑證
        selected = False
        try:
            sel_pat = matched_item.GetCurrentPattern(10010)  # SelectionItemPattern
            if sel_pat:
                sel_pat.QueryInterface(uia_mod.IUIAutomationSelectionItemPattern).Select()
                selected = True
        except Exception:
            pass

        if not selected:
            try:
                matched_item.SetFocus()
            except Exception:
                pass

        time.sleep(0.15)

        # 2. 點擊「確定」按鈕 (ControlType == Button 50000)
        btns = cert_win.FindAll(4, uia.CreatePropertyCondition(30003, 50000))
        for i in range(btns.Length):
            b = btns.GetElement(i)
            b_name = (b.CurrentName or "").strip()
            if b_name in ("確定", "確認", "OK"):
                try:
                    inv = b.GetCurrentPattern(10000)  # InvokePattern
                    inv.QueryInterface(uia_mod.IUIAutomationInvokePattern).Invoke()
                    return "selected"
                except Exception:
                    b_hwnd = b.CurrentNativeWindowHandle
                    if b_hwnd:
                        ctypes.windll.user32.SendMessageW(b_hwnd, 0x00F5, 0, 0)  # BM_CLICK
                        return "selected"
        return "not_found"
    except Exception:
        return None


def process_single_revoke(user_id=None):
    state.ensure_selenium()
    base_wait = 0.1 * state.vote_speed
    stop_cert_watcher = threading.Event()
    cert_watcher_thread = None

    if user_id:
        def _watch_cert_dialog():
            last_select = 0.0
            warned_missing = False
            while not stop_cert_watcher.is_set():
                if time.time() - last_select > 2.0 and _find_cert_dialog_hwnd():
                    res = _auto_select_cert_dialog(user_id)
                    if res == "selected":
                        last_select = time.time()
                        warned_missing = False
                        state.log_msg("✅ 已自動選擇對應帳號之憑證並點擊『確定』！")
                    elif res == "not_found" and not warned_missing:
                        warned_missing = True
                        state.log_msg("⚠️ 憑證視窗未找到符合目前帳號的憑證，請手動選擇並按確定...")
                stop_cert_watcher.wait(0.25)

        cert_watcher_thread = threading.Thread(target=_watch_cert_dialog, daemon=True)
        cert_watcher_thread.start()

    try:
        state.log_msg("進入撤銷確認頁面...")
        time.sleep(base_wait)

        miss_count = 0  # 用來記錄連續找不到按鈕的次數

        for step in range(1, 20):
            confirm_clicked = False
            time.sleep(base_wait)

            # 若憑證選擇視窗已出現，交給背景監看執行緒處理，直接進入等待結果階段
            if user_id and _find_cert_dialog_hwnd():
                break

            # 尋找第一種：一般網頁按鈕
            btns = state.driver.find_elements(
                state.By.XPATH,
                "//button[contains(text(),'確認')] | //a[contains(text(),'確認')] | //button[contains(text(),'確定')] | //input[@value='確認' or @value='確定']",
            )
            for btn in btns:
                try:
                    if btn.is_displayed():
                        btn.click()
                        confirm_clicked = True
                        state.log_msg("已點擊確認 (網頁按鈕)。")
                        break
                except Exception:
                    pass

            # 尋找第二種：系統提示視窗
            if not confirm_clicked:
                try:
                    msg_btn = state.driver.find_element(state.By.ID, "msgDialog_okBtn")
                    if msg_btn.is_displayed():
                        msg_btn.click()
                        confirm_clicked = True
                        state.log_msg("已同意確認 (系統提示視窗)。")
                except Exception:
                    pass

            # 尋找第三種：瀏覽器原生警告彈窗
            if not confirm_clicked:
                try:
                    alert = state.driver.switch_to.alert
                    alert_text = alert.text
                    alert.accept()
                    confirm_clicked = True
                    state.log_msg(f"已同意確認 (瀏覽器警告)，內容: [{alert_text}]")
                except Exception:
                    pass

            # 💡 智慧跳過邏輯：
            if confirm_clicked:
                miss_count = 0  # 如果有點到按鈕，代表還在確認流程中，重置計數器
            else:
                miss_count += 1  # 沒找到按鈕，累積失敗次數

            # 為了避免網頁只是稍微延遲，容忍連續找不到 3 次判定確認流程結束
            if miss_count >= 3:
                state.log_msg("已無更多確認按鈕，直接進入下一步...")
                break

        state.log_msg("偵測憑證選擇視窗中（將自動比對帳號憑證，若無符合項目再請手動操作）...")

        timeout_wait = 100
        start_wait = time.time()

        initial_windows = state.driver.window_handles
        logged_windows = set(initial_windows)
        logged_modals = set()

        while time.time() - start_wait < timeout_wait:
            try:
                current_windows = state.driver.window_handles
                for w in current_windows:
                    if w not in logged_windows:
                        state.driver.switch_to.window(w)
                        w_title = state.driver.title
                        w_url = state.driver.current_url
                        w_text = state.driver.find_element(state.By.TAG_NAME, "body").text.replace('\n', ' ')[:100]
                        state.log_msg(f"[偵測到新視窗] 標題: {w_title}")
                        state.log_msg(f"   - 網址: {w_url}")
                        state.log_msg(f"   - 內容預覽: {w_text}...")
                        logged_windows.add(w)
                        state.driver.switch_to.window(initial_windows[0])
            except Exception:
                try:
                    state.driver.switch_to.window(initial_windows[0])
                except Exception:
                    pass

            try:
                dialogs = state.driver.find_elements(state.By.CSS_SELECTOR, "div.modal, div.dialog, div[role='dialog'], iframe")
                for d in dialogs:
                    if d.is_displayed():
                        d_text = d.text.strip().replace('\n', ' ')
                        if d_text and d_text not in logged_modals and len(d_text) > 5:
                            state.log_msg(f"[偵測到網頁對話框] 內容: {d_text[:100]}...")
                            logged_modals.add(d_text)
            except Exception:
                pass

            try:
                final_msg_btn = state.driver.find_element(state.By.ID, "msgDialog_okBtn")
                if final_msg_btn.is_displayed():
                    final_msg_btn.click()
                    state.log_msg("已自動點擊憑證簽署後的最後確認按鈕 (msgDialog)！")
                    time.sleep(base_wait)
            except Exception:
                pass

            try:
                final_alert = state.driver.switch_to.alert
                alert_msg = final_alert.text
                final_alert.accept()
                state.log_msg(f"已自動同意憑證簽署後的警告視窗: [{alert_msg}]")
                time.sleep(base_wait)
            except Exception:
                pass

            # --- 🚀 終極優化：精準偵測撤銷成功頁面 ---
            try:
                current_url = state.driver.current_url
                body_text = state.driver.find_element(state.By.TAG_NAME, "body").text

                if "01_repeal.html" in current_url or "資料處理成功" in body_text:
                    state.log_msg("✅ 偵測到「資料處理成功」最終確認頁面！")

                    final_btns = state.driver.find_elements(
                        state.By.XPATH,
                        "//button[contains(text(),'確認')] | //a[contains(text(),'確認')] | //input[@value='確認' or @value='確定']",
                    )
                    for f_btn in final_btns:
                        if f_btn.is_displayed():
                            try:
                                f_btn.click()  # 先嘗試一般點擊
                            except Exception:
                                state.driver.execute_script("arguments[0].click();", f_btn)  # 被擋住就用 JS 強制點擊
                            state.log_msg("已點擊確認，撤銷完成！")
                            time.sleep(base_wait)
                            return True
            except Exception:
                pass
            # ------------------------------------------

            # 保留原本的防呆機制，如果直接跳回列表，也能判定成功
            try:
                if "tc_estock_welshas" in state.driver.current_url and state.driver.find_elements(state.By.NAME, 'qryStockId'):
                    state.log_msg("偵測到已返回列表頁面，接續下一筆。")
                    time.sleep(base_wait)
                    return True
            except Exception:
                pass

            time.sleep(base_wait)

        state.log_msg("等待手動操作與最後確認超時！")
        return False

    except Exception as e:
        state.log_msg(f"撤銷流程發生錯誤: {e}")
        return False
    finally:
        stop_cert_watcher.set()
        if cert_watcher_thread is not None:
            try:
                cert_watcher_thread.join(timeout=1.0)
            except Exception:
                pass


def auto_revoke(user_id, mode, stock_list):
    state.ensure_selenium()
    base_wait = 0.1 * state.vote_speed
    try:
        if "tc_estock_welshas" not in state.driver.current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

        for _ in range(50):
            if state.driver.find_elements(state.By.NAME, 'qryStockId'):
                break
            time.sleep(base_wait)

        if mode == "specific":
            for stock_id in stock_list:
                state.log_msg(f"正在搜尋並嘗試撤銷代號: {stock_id}")

                # --- 【優化：處理留 Email 或抽獎等干擾視窗】 ---
                pass_active_form()
                for _ in range(3):
                    clicked_anything = False
                    try:
                        skip_btns = state.driver.find_elements(state.By.ID, "comfirmDialog_skipBtn")
                        if skip_btns and skip_btns[0].is_displayed():
                            skip_btns[0].click()
                            clicked_anything = True

                        msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed():
                            msg_btns[0].click()
                            clicked_anything = True

                        robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                        if robot_close and robot_close[0].is_displayed():
                            robot_close[0].click()
                            clicked_anything = True
                    except Exception:
                        pass

                    if not clicked_anything:
                        break
                    time.sleep(base_wait)
                # ----------------------------------------------

                state.driver.find_element(state.By.NAME, 'qryStockId').clear()
                state.driver.find_element(state.By.NAME, 'qryStockId').send_keys(stock_id)

                # --- 【強化：雙重保險點擊查詢】 ---
                search_btn = state.driver.find_element(state.By.CSS_SELECTOR, 'a[onclick="qryByStockId();"]')
                try:
                    search_btn.click()
                except Exception:
                    state.driver.execute_script("arguments[0].click();", search_btn)
                # ----------------------------------

                time.sleep(base_wait)

                try:
                    rows = state.driver.find_elements(state.By.TAG_NAME, 'tr')
                    if len(rows) > 1 and str(stock_id) in rows[1].text:
                        # --- 【新增防護：準備點擊撤銷前，再清一次突然跳出來的遮罩】 ---
                        try:
                            msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                            if msg_btns and msg_btns[0].is_displayed():
                                msg_btns[0].click()

                            robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                            if robot_close and robot_close[0].is_displayed():
                                robot_close[0].click()
                            time.sleep(base_wait)
                        except Exception:
                            pass
                        # --------------------------------------------------------

                        revoke_links = rows[1].find_elements(state.By.XPATH, ".//a[contains(text(),'撤銷')]")
                        if revoke_links:
                            try:
                                revoke_links[0].click()
                            except Exception:
                                state.driver.execute_script("arguments[0].click();", revoke_links[0])

                            is_success = process_single_revoke(user_id=user_id)
                            if is_success:
                                state.session_results[user_id]['success'].append(str(stock_id))
                            else:
                                state.session_results[user_id]['fail_vote'].append(str(stock_id))
                        else:
                            state.log_msg(f"[{stock_id}] 找不到撤銷按鈕，可能尚未投票或無法撤銷。")
                            state.session_results[user_id]['fail_vote'].append(f"{stock_id} (無法撤銷)")
                    else:
                        state.log_msg(f"找不到代號: {stock_id}")
                except Exception as e:
                    state.log_msg(f"搜尋或點擊 [{stock_id}] 時出錯: {e}")

                if "tc_estock_welshas" not in state.driver.current_url:
                    state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                    time.sleep(base_wait)

        elif mode == "all":
            state.log_msg("開始掃描並撤銷所有已投票項目...")
            while True:
                found_revoke = False

                # --- 【優化：掃描前先處理留 Email 或抽獎等干擾視窗】 ---
                pass_active_form()
                for _ in range(3):
                    clicked_anything = False
                    try:
                        skip_btns = state.driver.find_elements(state.By.ID, "comfirmDialog_skipBtn")
                        if skip_btns and skip_btns[0].is_displayed():
                            skip_btns[0].click()
                            clicked_anything = True

                        msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed():
                            msg_btns[0].click()
                            clicked_anything = True

                        robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                        if robot_close and robot_close[0].is_displayed():
                            robot_close[0].click()
                            clicked_anything = True
                    except Exception:
                        pass

                    if not clicked_anything:
                        break
                    time.sleep(base_wait)
                # ---------------------------------------------------------

                try:
                    target_rows = state.driver.find_elements(state.By.XPATH, "//tr[.//a[contains(text(),'撤銷')]]")
                    if target_rows:
                        for row in target_rows:
                            try:
                                revoke_links = row.find_elements(state.By.XPATH, ".//a[contains(text(),'撤銷')]")
                                if revoke_links and revoke_links[0].is_displayed():
                                    row_text = row.text.split(" ")
                                    t_id = row_text[0]
                                    state.log_msg(f"發現可撤銷項目: {t_id}")

                                    try:
                                        revoke_links[0].click()
                                    except Exception:
                                        state.driver.execute_script("arguments[0].click();", revoke_links[0])

                                    found_revoke = True
                                    is_success = process_single_revoke(user_id=user_id)
                                    if is_success:
                                        state.session_results[user_id]['success'].append(str(t_id))
                                    else:
                                        state.session_results[user_id]['fail_vote'].append(str(t_id))

                                    if "tc_estock_welshas" not in state.driver.current_url:
                                        state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                                        time.sleep(base_wait)
                                    break
                            except state.StaleElementReferenceException:
                                continue
                except Exception as e:
                    state.log_msg(f"掃描列表錯誤: {e}")

                if not found_revoke:
                    # 檢查是否有下一頁（活動中可撤銷的股東會常位於後段分頁）
                    moved_next = False
                    try:
                        next_url = state.driver.execute_script("""
                            var tag = document.querySelector('table#tbDisplayTag');
                            if (!tag) return '';
                            var m = (tag.textContent || '').match(/頁次\\s*[:：]?\\s*(\\d+)\\s*\\/\\s*(\\d+)/);
                            if (!m) return '';
                            var cur = parseInt(m[1], 10), tot = parseInt(m[2], 10);
                            if (cur >= tot) return '';
                            var nextPageStr = String(cur + 1);
                            var links = tag.querySelectorAll('a[href]');
                            for (var i = 0; i < links.length; i++) {
                                var t = (links[i].textContent || '').trim();
                                var h = (links[i].getAttribute('href') || '').trim();
                                if (!h || h.indexOf('javascript:') === 0) continue;
                                if (t === nextPageStr || t.indexOf('下一頁') !== -1 || t.indexOf('下頁') !== -1) {
                                    return new URL(h, window.location.href).toString();
                                }
                            }
                            return '';
                        """)
                        if next_url:
                            state.log_msg("本頁無可撤銷項目，前往下一頁繼續掃描...")
                            state.driver.get(next_url)
                            time.sleep(max(0.4, base_wait * 2))
                            moved_next = True
                    except Exception:
                        pass

                    if not moved_next:
                        state.log_msg("------ 本帳號已無可撤銷項目 ------")
                        break

        return 0
    except Exception as e:
        state.log_msg(f"撤銷任務失敗: {e}")
        return 1
