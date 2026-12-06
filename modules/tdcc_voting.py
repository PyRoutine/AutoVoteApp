import time
from modules import state
from modules.storage import write_voteinfolist
from modules.tdcc_browser import pass_active_form


def voting():
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass
    base_wait = 0.1 * state.vote_speed
    start_time = time.time()
    max_vote_time = max(30.0, 300.0 * state.vote_speed)

    state.log_msg("進入投票頁面，開始偵測按鈕與流程...")

    # 用來避免某些重複洗頻的 Log
    logged_hidden_robot = False

    while time.time() - start_time < max_vote_time:
        try:
            time.sleep(base_wait)

            # 1. 處理機器人驗證與系統提示框 ($.modal.close)
            try:
                robot_close = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                if robot_close:
                    if robot_close[0].is_displayed():
                        state.log_msg("偵測到『機器人驗證或系統提示』視窗！嘗試點擊關閉...")
                        robot_close[0].click()
                        state.log_msg("已發送關閉指令。")
                        time.sleep(base_wait * 3)
                        continue
                    elif not logged_hidden_robot:
                        state.log_msg("發現機器人驗證按鈕")
                        logged_hidden_robot = True  # 只印一次避免洗畫面
            except Exception as e:
                state.log_msg(f"處理機器人驗證時發生錯誤: {e}")

            # 2. 處理「略過」按鈕
            try:
                ignore_btns = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick*="ignoreVote"]')
                if ignore_btns and ignore_btns[0].is_displayed():
                    state.log_msg("偵測到『略過』按鈕，嘗試點擊...")
                    ignore_btns[0].click()
                    state.log_msg("已點擊略過。")
                    time.sleep(base_wait * 5)
                    continue
            except Exception:
                pass  # 避免干擾主流程

            # 3. 處理「選擇權未行使」等特殊頁面
            try:
                body_list = state.driver.find_elements(state.By.TAG_NAME, "body")
                if body_list:
                    body_text = body_list[0].text
                    if "選擇權" in body_text and "未行使" in body_text:
                        clicked_backup = False
                        code_btns = state.driver.find_elements(state.By.CSS_SELECTOR, "button[onclick*='Next'], button[onclick*='goNext'], a[onclick*='Next']")
                        for btn in code_btns:
                            if btn.is_displayed():
                                state.log_msg("處理選擇權頁面，點擊下一步 (代碼綁定)...")
                                btn.click()
                                clicked_backup = True
                                break

                        if not clicked_backup:
                            text_btns = state.driver.find_elements(state.By.XPATH, "//button[contains(text(),'下一步')] | //a[contains(text(),'下一步')]")
                            if text_btns and text_btns[0].is_displayed():
                                state.log_msg("處理選擇權頁面，點擊下一步 (文字綁定)...")
                                text_btns[0].click()
                                clicked_backup = True

                        if clicked_backup:
                            time.sleep(base_wait * 2)
                            continue
            except state.StaleElementReferenceException:
                continue
            except Exception:
                pass

            # 4. 處理一般訊息對話框 (msgDialog)
            try:
                msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                if msg_btns and msg_btns[0].is_displayed():
                    state.log_msg("偵測到系統訊息對話框，嘗試點擊確認...")
                    msg_btns[0].click()
                    continue
            except Exception:
                pass

            # 5. 處理完成按鈕 (doProcess) -> 這是成功投完的最後一步
            try:
                finish_btns = state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick="doProcess();"]')
                if finish_btns and finish_btns[0].is_displayed():
                    state.log_msg("偵測到『完成投票』按鈕，點擊送出！")
                    finish_btns[0].click()
                    return True  # 成功結束
            except Exception:
                pass

            # 6. 執行投票動作 (點擊贊成/反對/棄權)
            clicked_vote = False
            try:
                js_script = ""
                if state.default_vote == "accept":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(1)'); if(a) { a.click(); return true; } else { return false; }"
                elif state.default_vote == "opposite":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(2)'); if(a) { a.click(); return true; } else { return false; }"
                elif state.default_vote == "abstain":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(3)'); if(a) { a.click(); return true; } else { return false; }"

                if js_script:
                    if state.driver.execute_script(js_script):
                        if not getattr(state.driver, '_logged_vote_action', False):  # 簡單防止重複洗頻
                            state.log_msg("已透過腳本執行預設投票")
                            state.driver._logged_vote_action = True
                        clicked_vote = True

                if state.manual_vote:
                    rows = state.driver.find_elements(state.By.XPATH, '//td/input[@type="radio"]/../..')
                    for row in rows:
                        txt = row.text
                        if any(k in txt for k in state.accept_list):
                            r_btns = row.find_elements(state.By.CSS_SELECTOR, 'input[value="A"]')
                            if r_btns:
                                r_btns[0].click()
                                clicked_vote = True
                        elif any(k in txt for k in state.opposite_list):
                            r_btns = row.find_elements(state.By.CSS_SELECTOR, 'input[value="O"]')
                            if r_btns:
                                r_btns[0].click()
                                clicked_vote = True
                        elif any(k in txt for k in state.abstain_list):
                            r_btns = row.find_elements(state.By.CSS_SELECTOR, 'input[value="C"]')
                            if r_btns:
                                r_btns[0].click()
                                clicked_vote = True
                    if clicked_vote:
                        state.log_msg("已依據關鍵字清單執行手動投票。")
            except Exception:
                pass

            if clicked_vote:
                time.sleep(base_wait)

            # 7. 處理推進流程的按鈕 (確認投票結果、下一步)
            action_taken = False

            # 7-1. 確認投票結果
            confirm_btns = state.driver.find_elements(state.By.XPATH, "//button[contains(text(),'確認投票結果')] | //a[contains(text(),'確認投票結果')]")
            for btn in confirm_btns:
                try:
                    if btn.is_displayed():
                        state.log_msg("準備點擊『確認投票結果』...")
                        btn.click()
                        action_taken = True
                        break
                except state.StaleElementReferenceException:
                    continue

            # 7-2. 下一步
            if not action_taken:
                next_btns = state.driver.find_elements(state.By.XPATH, "//button[contains(text(),'下一步')] | //a[contains(text(),'下一步')]")
                for btn in next_btns:
                    try:
                        if btn.is_displayed():
                            state.log_msg("準備點擊『下一步』...")
                            btn.click()
                            action_taken = True
                            time.sleep(base_wait * 2)
                            break
                    except state.StaleElementReferenceException:
                        continue

            # 7-3. 其他腳本觸發的流程按鈕
            if not action_taken:
                selectors = [
                    'button[onclick="voteObj.checkVote(); return false;"]',
                    'button[onclick="voteObj.ignoreVote();voteObj.goNext(); return false;"]',
                    'button[onclick="voteObj.checkMeetingPartner(); return false;"]',
                ]
                for sel in selectors:
                    btns = state.driver.find_elements(state.By.CSS_SELECTOR, sel)
                    for btn in btns:
                        try:
                            if btn.is_displayed():
                                state.log_msg("點擊系統流程輔助按鈕...")
                                btn.click()
                                action_taken = True
                                break
                        except state.StaleElementReferenceException:
                            continue
                    if action_taken:
                        break

            # 8. 處理放棄按鈕 (防呆)
            if not action_taken:
                gu_btn = state.driver.find_elements(state.By.CSS_SELECTOR, 'a[href="javascript:giveUp();"]')
                if gu_btn and gu_btn[0].is_displayed():
                    state.log_msg("發現『放棄』按鈕，執行點擊...")
                    gu_btn[0].click()

        except state.StaleElementReferenceException:
            # 這是 Selenium 常見狀況，代表網頁正在刷新，元素失效，直接繼續下一次迴圈即可
            continue
        except Exception:
            # 捕捉其他未預期的錯誤，但不中斷迴圈
            pass

    state.log_msg("投票流程超時，未能完成該筆投票。")
    return False


def autovote(user_ID):
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    if user_ID not in state.session_results:
        state.session_results[user_ID] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}

    failed_attempts = set()
    base_wait = 0.1 * state.vote_speed

    try:
        state.log_msg("開始自動掃描未投票項目...")
        pass_active_form()
        if "tc_estock_welshas" not in state.driver.current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

        for _ in range(50):
            if state.driver.find_elements(state.By.NAME, 'qryStockId'):
                break
            time.sleep(base_wait)

        state.log_msg("------ 列表掃描中 ------")
        page_turn_count = 0  # === ✨ 新增：翻頁計數器 ===

        while True:
            pass_active_form()
            try:
                # 🚀 神級優化：直接用 XPATH 一次性篩選出包含「未投票」文字的列
                target_rows = state.driver.find_elements(state.By.XPATH, "//tr[contains(., '未投票')]")
                target_row = None
                target_stock_id = ""
                target_stock_name = ""

                if target_rows:
                    for row in target_rows:
                        try:
                            row_text = row.text
                            if "未投票" in row_text:
                                parts = row_text.split(" ")
                                s_id = parts[0]
                                if s_id in failed_attempts:
                                    continue
                                target_row = row
                                target_stock_id = s_id
                                target_stock_name = parts[1] if len(parts) > 1 else ""
                                break
                        except state.StaleElementReferenceException:
                            continue

                if target_row:
                    state.log_msg(f"發現未投票: {target_stock_id} {target_stock_name}")

                    # === 局部重試機制 (解決 StaleElement 導致的漏投) ===
                    retry_count = 0
                    success_this_row = False

                    while retry_count < 3 and not success_this_row:
                        try:
                            # 重新定位該行元素，避免上一秒抓到的 target_row 已經過期失效
                            current_rows = state.driver.find_elements(state.By.XPATH, f"//tr[contains(., '{target_stock_id}') and contains(., '未投票')]")
                            if not current_rows:
                                state.log_msg(f"[{target_stock_id}] 畫面已找不到該筆未投票，可能已處理或跳頁...")
                                break  # 跳出局部重試

                            safe_row = current_rows[0]
                            tds = safe_row.find_elements(state.By.TAG_NAME, 'td')

                            if len(tds) > 3:
                                btns = tds[3].find_elements(state.By.TAG_NAME, 'a')
                                if btns:
                                    try:
                                        btns[0].click()
                                    except Exception:
                                        state.driver.execute_script("arguments[0].click();", btns[0])

                                    time.sleep(base_wait * 2)

                                    msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                                    if msg_btns and msg_btns[0].is_displayed():
                                        try:
                                            msg_btns[0].click()
                                        except Exception:
                                            pass

                                    is_success = voting()
                                    record_text = f"{target_stock_id} {target_stock_name}".strip()

                                    if is_success:
                                        if user_ID not in state.voteinfolist:
                                            state.voteinfolist[user_ID] = {}
                                        if isinstance(state.voteinfolist[user_ID], list):
                                            state.voteinfolist[user_ID] = {sid: 0 for sid in state.voteinfolist[user_ID]}

                                        if target_stock_id not in state.voteinfolist[user_ID]:
                                            state.voteinfolist[user_ID][target_stock_id] = 0
                                        write_voteinfolist(state.voteinfolist)
                                        state.session_results[user_ID]['success'].append(record_text)
                                        state.log_msg(f"[{target_stock_id}] 投票成功！")
                                    else:
                                        state.session_results[user_ID]['fail_vote'].append(record_text)
                                        state.log_msg(f"[{target_stock_id}] 投票未完成")
                                        failed_attempts.add(target_stock_id)

                                    success_this_row = True

                                    if "tc_estock_welshas" not in state.driver.current_url:
                                        state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                                        time.sleep(base_wait * 2)
                                else:
                                    raise Exception("找不到進入投票的 <a> 按鈕")
                            else:
                                raise Exception("表格 <td> 欄位數量不足")

                        except state.StaleElementReferenceException:
                            retry_count += 1
                            state.log_msg(f"[{target_stock_id}] 元素失效 (畫面刷新)，進行第 {retry_count} 次重試...")
                            time.sleep(base_wait * 2)
                        except Exception as e:
                            retry_count += 1
                            state.log_msg(f"[{target_stock_id}] 單筆處理異常: {e}，進行第 {retry_count} 次重試...")
                            time.sleep(base_wait * 2)

                    if not success_this_row:
                        state.log_msg(f"[{target_stock_id}] 連續重試 3 次失敗，放棄此筆，繼續下一筆。")
                        failed_attempts.add(target_stock_id)
                        if "tc_estock_welshas" not in state.driver.current_url:
                            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                            time.sleep(base_wait * 2)

                else:
                    # === ✨ 新增：自動翻頁檢查機制 (最多翻 2 頁) ===
                    found_next_page = False

                    if page_turn_count < 2:  # 限制判斷：小於 2 次才允許翻頁
                        try:
                            next_btns = state.driver.find_elements(
                                state.By.XPATH,
                                "//a[contains(text(),'下一頁') or contains(text(),'下頁')] | //button[contains(text(),'下一頁') or contains(text(),'下頁')] | //input[@value='下一頁' or @value='下頁']",
                            )

                            for btn in next_btns:
                                if btn.is_displayed():
                                    btn_class = btn.get_attribute("class") or ""
                                    if "disable" not in btn_class.lower():
                                        page_turn_count += 1  # 翻頁前計數 +1
                                        state.log_msg(f"目前頁面無未投票，翻至第 {page_turn_count + 1} 頁檢查 (剩餘額度: {2 - page_turn_count})...")
                                        try:
                                            btn.click()
                                        except Exception:
                                            state.driver.execute_script("arguments[0].click();", btn)
                                        time.sleep(base_wait * 3)
                                        found_next_page = True
                                        break
                        except Exception as page_e:
                            state.log_msg(f"翻頁檢查時發生錯誤: {page_e}")
                    else:
                        state.log_msg("已達最大自動翻頁限制 (2頁)，停止往下掃描以節省時間。")

                    if found_next_page:
                        continue
                    else:
                        state.log_msg("------ 頁面掃描完畢，本帳號無待辦事項 ------")
                        break
            except Exception as e:
                state.log_msg(f"列表掃描錯誤: {e}")
                return 1
        return 0
    except Exception as e:
        state.log_msg(f"Autovote 執行失敗: {e}")
        return 1
