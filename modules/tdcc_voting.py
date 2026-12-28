import time
from modules import state
from modules.storage import write_voteinfolist
from modules.tdcc_browser import pass_active_form


_JS_VOTING_STEP = """
var defaultVote = arguments[0];
var manualVote = arguments[1];
var acceptList = arguments[2] || [];
var oppositeList = arguments[3] || [];
var abstainList = arguments[4] || [];
var deferFinish = !!arguments[5];

function isVisible(el) {
    if (!el) return false;
    var s = window.getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
}

function isClickable(el) {
    if (!isVisible(el)) return false;
    var r = el.getBoundingClientRect();
    if (r.top >= 0 && r.left >= 0 && r.bottom <= window.innerHeight && r.right <= window.innerWidth) {
        var topEl = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        if (topEl && topEl !== el && !el.contains(topEl) && !topEl.contains(el)) {
            return false;
        }
    }
    return true;
}

function findVisibleByText(tags, keyword) {
    var nodes = document.querySelectorAll(tags);
    for (var i = 0; i < nodes.length; i++) {
        if (isClickable(nodes[i]) && (nodes[i].textContent || '').indexOf(keyword) !== -1) {
            return nodes[i];
        }
    }
    return null;
}

// 0. 若畫面正在「憑證簽章中」，絕不穿透遮罩重複點擊底層按鈕
var bodyText = document.body ? (document.body.innerText || '') : '';
if (bodyText.indexOf('憑證簽章中') !== -1) {
    return { action: 'signing' };
}

// 1. 處理機器人驗證與系統提示框 ($.modal.close)
var robotClose = document.querySelector('button[onclick="$.modal.close();return false;"]');
if (robotClose) {
    if (isVisible(robotClose)) {
        robotClose.click();
        return { action: 'robot_close' };
    }
}
var hasHiddenRobot = !!robotClose;

// 2. 處理「略過」按鈕
var ignoreBtn = document.querySelector('button[onclick*="ignoreVote"]');
if (isVisible(ignoreBtn)) {
    ignoreBtn.click();
    return { action: 'ignore_vote', hasHiddenRobot: hasHiddenRobot };
}

// 3. 處理「選擇權未行使」等特殊頁面
if (bodyText.indexOf('選擇權') !== -1 && bodyText.indexOf('未行使') !== -1) {
    var codeBtns = document.querySelectorAll("button[onclick*='Next'], button[onclick*='goNext'], a[onclick*='Next']");
    for (var i = 0; i < codeBtns.length; i++) {
        if (isVisible(codeBtns[i])) {
            codeBtns[i].click();
            return { action: 'option_next_code', hasHiddenRobot: hasHiddenRobot };
        }
    }
    var txtNext = findVisibleByText('button, a', '下一步');
    if (txtNext) {
        txtNext.click();
        return { action: 'option_next_text', hasHiddenRobot: hasHiddenRobot };
    }
}

// 4. 處理一般訊息對話框 (msgDialog)
var msgBtn = document.getElementById('msgDialog_okBtn');
if (isVisible(msgBtn)) {
    msgBtn.click();
    return { action: 'msg_ok', hasHiddenRobot: hasHiddenRobot };
}

// 5. 處理完成按鈕 (doProcess) -> 最後一步
var finishBtn = document.querySelector('button[onclick="doProcess();"]');
if (isClickable(finishBtn)) {
    if (deferFinish) {
        return { action: 'finish_ready', hasHiddenRobot: hasHiddenRobot };
    }
    finishBtn.click();
    return { action: 'finish', hasHiddenRobot: hasHiddenRobot };
}

// 6. 執行投票動作 (預設投票 + 關鍵字手動投票)
var clickedDefault = false;
var clickedManual = false;
var nth = defaultVote === 'accept' ? 1 : (defaultVote === 'opposite' ? 2 : (defaultVote === 'abstain' ? 3 : 0));
if (nth > 0) {
    var defA = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(' + nth + ')');
    if (defA) {
        defA.click();
        clickedDefault = true;
    }
}

if (manualVote) {
    var radios = document.querySelectorAll('td input[type="radio"]');
    var visitedRows = new Set();
    for (var i = 0; i < radios.length; i++) {
        var row = radios[i].closest('tr');
        if (!row || visitedRows.has(row)) continue;
        visitedRows.add(row);
        var txt = row.innerText || '';
        var targetVal = '';
        if (acceptList.some(function(k) { return txt.indexOf(k) !== -1; })) {
            targetVal = 'A';
        } else if (oppositeList.some(function(k) { return txt.indexOf(k) !== -1; })) {
            targetVal = 'O';
        } else if (abstainList.some(function(k) { return txt.indexOf(k) !== -1; })) {
            targetVal = 'C';
        }
        if (targetVal) {
            var rBtn = row.querySelector('input[value="' + targetVal + '"]');
            if (rBtn) {
                rBtn.click();
                clickedManual = true;
            }
        }
    }
}

// 7. 處理推進流程的按鈕 (確認投票結果、下一步、流程輔助按鈕、放棄)
var flowAction = '';
var confirmBtn = findVisibleByText('button, a', '確認投票結果');
if (confirmBtn) {
    confirmBtn.click();
    flowAction = 'confirm';
} else {
    var nextBtn = findVisibleByText('button, a', '下一步');
    if (nextBtn) {
        nextBtn.click();
        flowAction = 'next';
    } else {
        var selectors = [
            'button[onclick="voteObj.checkVote(); return false;"]',
            'button[onclick="voteObj.ignoreVote();voteObj.goNext(); return false;"]',
            'button[onclick="voteObj.checkMeetingPartner(); return false;"]'
        ];
        for (var s = 0; s < selectors.length; s++) {
            var fBtn = document.querySelector(selectors[s]);
            if (isVisible(fBtn)) {
                fBtn.click();
                flowAction = 'flow_btn';
                break;
            }
        }
        if (!flowAction) {
            var guBtn = document.querySelector('a[href="javascript:giveUp();"]');
            if (isVisible(guBtn)) {
                guBtn.click();
                flowAction = 'give_up';
            }
        }
    }
}

return {
    action: flowAction || (clickedDefault || clickedManual ? 'voted' : 'idle'),
    clickedDefault: clickedDefault,
    clickedManual: clickedManual,
    hasHiddenRobot: hasHiddenRobot
};
"""


def voting():
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass
    base_wait = 0.1 * state.vote_speed
    poll_wait = min(0.08, max(0.03, base_wait * 0.4))
    start_time = time.time()
    max_vote_time = max(30.0, 300.0 * state.vote_speed)

    state.log_msg("進入投票頁面，開始偵測按鈕與流程...")
    logged_hidden_robot = False
    logged_vote_action = False
    logged_signing = False

    while time.time() - start_time < max_vote_time:
        try:
            time.sleep(poll_wait)

            is_parallel = getattr(state, "active_parallel_workers", 1) > 1
            res = state.driver.execute_script(
                _JS_VOTING_STEP,
                state.default_vote,
                bool(state.manual_vote),
                state.accept_list,
                state.opposite_list,
                state.abstain_list,
                is_parallel,
            ) or {}

            action = res.get("action", "idle")
            if action == "signing":
                if not logged_signing:
                    state.log_msg("偵測到『憑證簽章中』，靜待簽章完成...")
                    logged_signing = True
                time.sleep(0.3)
                continue
            else:
                logged_signing = False

            if res.get("hasHiddenRobot") and not logged_hidden_robot:
                state.log_msg("發現機器人驗證按鈕")
                logged_hidden_robot = True

            if res.get("clickedDefault") and not logged_vote_action:
                state.log_msg("已透過腳本執行預設投票")
                logged_vote_action = True
            if res.get("clickedManual"):
                state.log_msg("已依據關鍵字清單執行手動投票。")

            if action == "finish_ready":
                state.log_msg("偵測到『完成投票』按鈕，排隊取得憑證簽章通道後送出...")
                with state.cert_lock:
                    clicked_ok = state.driver.execute_script("""
                        var btn = document.querySelector('button[onclick="doProcess();"]');
                        if (btn) { btn.click(); return true; }
                        return false;
                    """)
                    if clicked_ok:
                        # 短暫等待憑證簽章遮罩完成再釋放鎖，避免多開簽章衝突
                        sign_wait_start = time.time()
                        while time.time() - sign_wait_start < 6.0:
                            time.sleep(0.25)
                            try:
                                still_signing = state.driver.execute_script("""
                                    var t = document.body ? (document.body.innerText || '') : '';
                                    return t.indexOf('憑證簽章中') !== -1;
                                """)
                                if not still_signing:
                                    break
                            except Exception:
                                break
                        state.log_msg("已送出『完成投票』！")
                        return True
                continue
            elif action == "finish":
                state.log_msg("偵測到『完成投票』按鈕，點擊送出！")
                return True
            elif action == "robot_close":
                state.log_msg("偵測到『機器人驗證或系統提示』視窗！嘗試點擊關閉...")
                state.log_msg("已發送關閉指令。")
                time.sleep(min(0.25, base_wait * 2))
            elif action == "ignore_vote":
                state.log_msg("偵測到『略過』按鈕，嘗試點擊...")
                state.log_msg("已點擊略過。")
                time.sleep(min(0.35, base_wait * 3))
            elif action == "option_next_code":
                state.log_msg("處理選擇權頁面，點擊下一步 (代碼綁定)...")
                time.sleep(min(0.2, base_wait * 1.5))
            elif action == "option_next_text":
                state.log_msg("處理選擇權頁面，點擊下一步 (文字綁定)...")
                time.sleep(min(0.2, base_wait * 1.5))
            elif action == "msg_ok":
                state.log_msg("偵測到系統訊息對話框，嘗試點擊確認...")
            elif action == "confirm":
                state.log_msg("準備點擊『確認投票結果』...")
                time.sleep(max(0.5, min(1.0, base_wait * 3)))
            elif action == "next":
                state.log_msg("準備點擊『下一步』...")
                time.sleep(min(0.2, base_wait * 1.5))
            elif action == "flow_btn":
                state.log_msg("點擊系統流程輔助按鈕...")
            elif action == "give_up":
                state.log_msg("發現『放棄』按鈕，執行點擊...")

        except state.StaleElementReferenceException:
            continue
        except Exception:
            pass

    state.log_msg("投票流程超時，未能完成該筆投票。")
    return False


def autovote(user_ID):
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    state.ensure_session_result_bucket(user_ID)

    failed_attempts = set()
    base_wait = 0.1 * state.vote_speed

    try:
        state.log_msg("開始自動掃描未投票項目...")
        pass_active_form()
        if "tc_estock_welshas" not in state.driver.current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

        for _ in range(100):
            if state.driver.find_elements(state.By.NAME, 'qryStockId'):
                break
            time.sleep(min(0.05, base_wait))

        state.log_msg("------ 列表掃描中 ------")
        page_turn_count = 0  # === ✨ 新增：翻頁計數器 ===

        while True:
            pass_active_form()
            try:
                # 單次 JS 掃描當頁第一筆不在 failed_attempts 的未投票列
                found_item = state.driver.execute_script("""
                    var failed = new Set(arguments[0] || []);
                    var rows = document.querySelectorAll('tr');
                    for (var i = 0; i < rows.length; i++) {
                        var txt = (rows[i].innerText || '').trim();
                        if (txt.indexOf('未投票') !== -1) {
                            var parts = txt.split(/\\s+/);
                            var sid = parts[0] || '';
                            if (sid && !failed.has(sid)) {
                                return { id: sid, name: parts[1] || '' };
                            }
                        }
                    }
                    return null;
                """, list(failed_attempts))

                target_row = bool(found_item)
                target_stock_id = found_item["id"] if found_item else ""
                target_stock_name = found_item["name"] if found_item else ""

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
                                        with state.results_lock:
                                            if user_ID not in state.voteinfolist:
                                                state.voteinfolist[user_ID] = {}
                                            if isinstance(state.voteinfolist[user_ID], list):
                                                state.voteinfolist[user_ID] = {sid: 0 for sid in state.voteinfolist[user_ID]}

                                            if target_stock_id not in state.voteinfolist[user_ID]:
                                                state.voteinfolist[user_ID][target_stock_id] = 0
                                        write_voteinfolist(state.voteinfolist, user_id=user_ID)
                                        state.append_session_result(user_ID, 'success', record_text)
                                        state.log_msg(f"[{target_stock_id}] 投票成功！")
                                    else:
                                        state.append_session_result(user_ID, 'fail_vote', record_text)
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
