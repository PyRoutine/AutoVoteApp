import time
from modules import state
from modules.tdcc_browser import pass_active_form


def process_single_revoke():
    state.ensure_selenium()
    base_wait = 0.1 * state.vote_speed
    try:
        state.log_msg("進入撤銷確認頁面...")
        time.sleep(base_wait)

        miss_count = 0  # 用來記錄連續找不到按鈕的次數

        for step in range(1, 20):
            confirm_clicked = False
            time.sleep(base_wait)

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

        state.log_msg("等待手動介入選擇憑證... (請在跳出的視窗中操作)")
        state.log_msg("程式正在背景偵測彈出的視窗，並會自動幫您點擊最後的確認按鈕...")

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

                            is_success = process_single_revoke()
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
                                    is_success = process_single_revoke()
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
                    state.log_msg("------ 本帳號已無可撤銷項目 ------")
                    break

        return 0
    except Exception as e:
        state.log_msg(f"撤銷任務失敗: {e}")
        return 1
