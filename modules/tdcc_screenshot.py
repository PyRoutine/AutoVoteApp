import os
import io
import re
import glob
import time
import base64
import datetime
from concurrent.futures import ThreadPoolExecutor
from modules import state
from modules.storage import generate_combined_egift_file
from modules.tdcc_browser import pass_active_form

_save_executor = ThreadPoolExecutor(max_workers=2)
_pending_save_futures = []


def _write_png_bytes(file_path, data):
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    with open(file_path, "wb") as f:
        f.write(data)


def flush_screenshot_saves():
    """等待所有背景寫檔中的截圖落盤完成。"""
    global _pending_save_futures
    futures = _pending_save_futures
    _pending_save_futures = []
    for fut in futures:
        try:
            fut.result(timeout=15)
        except Exception as e:
            state.log_msg(f"背景寫入截圖失敗: {e}")


def _wait_for_paint():
    """等待 2 個 requestAnimationFrame 確保 CSS zoom 與版面重繪完成。"""
    try:
        state.driver.execute_async_script(
            "var cb = arguments[0]; requestAnimationFrame(function(){ requestAnimationFrame(cb); });"
        )
    except Exception:
        time.sleep(0.05)
    # 若使用者刻意調慢 shot_speed (> 1.0)，保留額外緩衝給慢速機器
    if state.shot_speed > 1.0:
        time.sleep(min(0.4, (state.shot_speed - 1.0) * 0.15))


def _wait_back_to_list(row_index, poll_wait):
    """單次 JS 快速檢查返回列表後的表格就緒狀態。"""
    for _ in range(120):
        try:
            ready = state.driver.execute_script(
                "return !!(document.querySelector('[name=\"qryStockId\"]') && document.querySelectorAll('tr').length > arguments[0]);",
                row_index,
            )
            if ready:
                return
        except Exception:
            pass
        time.sleep(poll_wait)


def screenshot(user_id, info, override_name=None):
    state.ensure_selenium()
    try:
        state.driver.execute_script("""
            document.body.style.width = '1600px';      
            document.body.style.minWidth = '1600px';   
            document.body.style.marginLeft = '0px';
            document.body.style.zoom = '1.1'; 
        """)
        _wait_for_paint()

        x_start, y_start = 255, 170
        width_rect, height_rect = 1248, 339

        display_name = override_name if override_name else state.user_name_map.get(user_id, str(user_id))
        stock_name = info[1].replace('*', '')
        stock_name = state.clean_filename(stock_name)
        if len(stock_name) > 20:
            stock_name = stock_name[:20]

        date_prefix = datetime.datetime.now().strftime("%Y%m%d")

        if state.screenshot_mode == 1:
            save_dir = os.path.join(state.base_path, display_name)
            filename = f"{date_prefix}_{info[0]}_{stock_name}.png"
        else:
            safe_display_name = display_name if len(display_name) < 10 else display_name[:10]
            save_dir = state.base_path
            filename = f"{date_prefix}_{info[0]}_{stock_name}_{safe_display_name}.png"

        save_path = os.path.join(save_dir, filename)

        # 優先使用 CDP 直接區域截圖（免截整頁、免 PIL 編解碼），失敗則自動回退 PIL 裁切
        png_bytes = None
        try:
            body_offset = state.driver.execute_script("""
                var r = document.body.getBoundingClientRect();
                return { x: Math.max(0, r.left + window.scrollX), y: Math.max(0, r.top + window.scrollY) };
            """) or {"x": 0, "y": 0}
            cdp_res = state.driver.execute_cdp_cmd("Page.captureScreenshot", {
                "format": "png",
                "fromSurface": True,
                "captureBeyondViewport": True,
                "clip": {
                    "x": body_offset["x"] + x_start,
                    "y": body_offset["y"] + y_start,
                    "width": width_rect,
                    "height": height_rect,
                    "scale": 1,
                },
            })
            if cdp_res and cdp_res.get("data"):
                png_bytes = base64.b64decode(cdp_res["data"])
        except Exception:
            png_bytes = None

        if png_bytes is not None:
            _pending_save_futures.append(_save_executor.submit(_write_png_bytes, save_path, png_bytes))
        else:
            from PIL import Image
            body_el = state.driver.find_element(state.By.TAG_NAME, "body")
            png_data = body_el.screenshot_as_png
            img = Image.open(io.BytesIO(png_data))
            cropped_img = img.crop((x_start, y_start, min(img.width, x_start + width_rect), min(img.height, y_start + height_rect)))
            os.makedirs(save_dir, exist_ok=True)
            cropped_img.save(save_path)
            try:
                img.close()
            except Exception:
                pass

        state.log_msg(f"截圖已保存: {filename}")
        return 0
    except Exception as e:
        state.log_msg(f"截圖失敗: {e}")
        return 1


def auto_screenshot(user_id, stock_id):
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    if user_id not in state.session_results:
        state.session_results[user_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}
    if 'success_screenshot' not in state.session_results[user_id]:
        state.session_results[user_id]['success_screenshot'] = []

    base_wait = 0.1 * state.shot_speed
    poll_wait = min(0.05, max(0.03, base_wait))
    try:
        state.log_msg(f"搜尋股票: {stock_id}")
        pass_active_form()
        if "tc_estock_welshas.html" not in state.driver.current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

        try:
            state.driver.execute_script("document.body.style.zoom = '100%'")
        except Exception:
            pass

        for _ in range(100):
            try:
                state.driver.find_element(state.By.NAME, 'qryStockId')
                break
            except Exception:
                time.sleep(base_wait)

        state.driver.find_element(state.By.NAME, 'qryStockId').clear()
        state.driver.find_element(state.By.NAME, 'qryStockId').send_keys(stock_id)
        # --- 【強化：單筆補圖查詢加入強力點擊】 ---
        search_btn = state.driver.find_element(state.By.CSS_SELECTOR, 'a[onclick="qryByStockId();"]')
        try:
            search_btn.click()
        except Exception:
            state.driver.execute_script("arguments[0].click();", search_btn)
        # ----------------------------------------

        # === 單次 JS 快速確認表格載入穩定 ===
        matching_rows_count = 0
        stable_count = 0
        sid_str = str(stock_id)
        for _ in range(100):
            time.sleep(poll_wait)
            try:
                current_count = state.driver.execute_script("""
                    var sid = arguments[0];
                    var rows = document.querySelectorAll('tr');
                    var cnt = 0;
                    for (var i = 1; i < rows.length; i++) {
                        if ((rows[i].innerText || '').indexOf(sid) !== -1) cnt++;
                    }
                    return cnt;
                """, sid_str) or 0

                if current_count > 0:
                    if current_count == matching_rows_count:
                        stable_count += 1
                        if stable_count >= 2:
                            break
                    else:
                        matching_rows_count = current_count
                        stable_count = 0
            except Exception:
                pass

        if matching_rows_count == 0:
            state.log_msg(f"找不到代號: {stock_id}")
            state.session_results[user_id]['fail_screenshot'].append(stock_id)
            return 2

        final_return_code = 0

        for row_index in range(1, matching_rows_count + 1):
            try:
                # 重新抓取列
                rows = state.driver.find_elements(state.By.TAG_NAME, 'tr')
                if row_index >= len(rows):
                    state.log_msg(f"第 {row_index} 筆無法定位 (可能表格未載入完整)")
                    break

                current_row = rows[row_index]
                row_status_text = current_row.text

                if "未投票" in row_status_text:
                    state.log_msg(f"[{stock_id}] 第 {row_index} 筆狀態為「未投票」，跳過截圖任務。")
                    state.session_results[user_id]['fail_screenshot'].append(f"{stock_id} (未投票)")
                    if final_return_code == 0:
                        final_return_code = 2
                    continue

                tds = current_row.find_elements(state.By.TAG_NAME, 'td')
                if len(tds) >= 5:
                    egift_text = tds[4].text.strip()
                    if "Y" in egift_text:
                        state.session_egift_count += 1
                        state.log_msg(f"[{stock_id}] 第 {row_index} 筆符合 E-Gift 資格，跳過截圖！")
                        report_text = f"{stock_id} (E-Gift免截圖)"
                        state.session_results[user_id]['success_screenshot'].append(report_text)
                        continue

                parts = row_status_text.split(" ")
                voteinfo = parts[0:2]

                # === 🌟 檔名與重複檢測優化 ===
                if matching_rows_count > 1:
                    voteinfo[1] = f"{voteinfo[1]}-{row_index}"

                report_text = f"{voteinfo[0]} {voteinfo[1]}".strip() if len(voteinfo) > 1 else stock_id

                stock_id_str = voteinfo[0]
                stock_name_str = state.clean_filename(voteinfo[1].replace('*', ''))
                if len(stock_name_str) > 20:
                    stock_name_str = stock_name_str[:20]

                current_user_name = state.clean_filename(state.user_name_map.get(user_id, str(user_id)))
                safe_display_name = current_user_name if len(current_user_name) < 10 else current_user_name[:10]

                # ================= 【第一道防線：列表頁提前比對】 =================
                if matching_rows_count == 1:
                    pattern_mode1 = os.path.join(state.base_path, current_user_name, f"*_{stock_id_str}_{stock_name_str}.png")
                    pattern_mode2 = os.path.join(state.base_path, f"*_{stock_id_str}_{stock_name_str}_{safe_display_name}.png")

                    if glob.glob(pattern_mode1) or glob.glob(pattern_mode2):
                        state.log_msg(f"[{stock_id_str}] [{current_user_name}] 圖片已存在，提前跳過截圖。")
                        state.session_results[user_id]['success_screenshot'].append(f"{report_text} (已存在跳過)")
                        continue
                # ===========================================================================

                page_loaded = False
                for attempt in range(5):
                    try:
                        if state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick*="back"], input[onclick*="back"]'):
                            page_loaded = True
                            break
                        msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed():
                            msg_btns[0].click()
                            time.sleep(base_wait)
                    except Exception:
                        pass

                    try:
                        current_row = state.driver.find_elements(state.By.TAG_NAME, 'tr')[row_index]
                        links = current_row.find_elements(state.By.TAG_NAME, 'a')
                        target_link = None
                        for link in links:
                            if "查詢" in link.text:
                                target_link = link
                                break
                        if target_link:
                            if attempt > 0:
                                state.log_msg(f"第 {attempt+1} 次嘗試進入頁面...")
                            target_link.click()
                            for _ in range(100):
                                if state.driver.find_elements(state.By.CSS_SELECTOR, 'button[onclick*="back"], input[onclick*="back"]'):
                                    page_loaded = True
                                    break
                                msg_btns = state.driver.find_elements(state.By.ID, "msgDialog_okBtn")
                                if msg_btns and msg_btns[0].is_displayed():
                                    try:
                                        msg_btns[0].click()
                                    except Exception:
                                        pass
                                time.sleep(base_wait)
                            if page_loaded:
                                break
                        else:
                            time.sleep(base_wait * 2)
                            continue
                    except Exception:
                        time.sleep(base_wait * 2)

                if not page_loaded:
                    try:
                        nav_btns = state.driver.find_elements(state.By.XPATH, "//button | //a | //input[@type='button']")
                        for btn in nav_btns:
                            if not btn.is_displayed():
                                continue
                            txt = btn.text.strip()
                            val = btn.get_attribute("value")
                            check_str = (txt + str(val)).strip()
                            if "返回" in check_str or "上一頁" in check_str or "列表" in check_str:
                                page_loaded = True
                                break
                    except Exception:
                        pass

                if not page_loaded:
                    state.log_msg(f"[{stock_id}] 第 {row_index} 筆進入內頁失敗，跳過截圖")
                    state.session_results[user_id]['fail_screenshot'].append(report_text)
                    if final_return_code == 0:
                        final_return_code = 2
                    continue

                try:
                    state.driver.execute_script("document.body.style.zoom = '100%'")
                except Exception:
                    pass

                actual_display_name = state.user_name_map.get(user_id, str(user_id))

                if state.name_source_mode == 2:
                    detected_name = ""
                    start_search = time.time()
                    while time.time() - start_search < 3.0:
                        try:
                            btn = state.driver.find_element(state.By.ID, "msgDialog_okBtn")
                            if btn.is_displayed():
                                btn.click()
                        except Exception:
                            pass
                        try:
                            state.driver.execute_script("document.body.style.zoom = '100%'")
                        except Exception:
                            pass

                        try:
                            try:
                                name_td = state.driver.find_element(state.By.XPATH, "//th[contains(text(), '戶名')]/following-sibling::td")
                                if name_td and name_td.text.strip():
                                    detected_name = name_td.text.strip()
                            except Exception:
                                pass

                            if not detected_name:
                                try:
                                    trs = state.driver.find_elements(state.By.TAG_NAME, "tr")
                                    for tr in trs:
                                        if "戶名" in tr.text:
                                            tds = tr.find_elements(state.By.TAG_NAME, "td")
                                            if tds:
                                                detected_name = tds[-1].text.strip()
                                                break
                                except Exception:
                                    pass

                            if not detected_name:
                                body_text = state.driver.find_element(state.By.TAG_NAME, "body").text
                                match = re.search(r'戶名\s*[:：]?\s*([^\s　]+)', body_text)
                                if match:
                                    potential_name = match.group(1)
                                    if 2 <= len(potential_name) <= 20:
                                        detected_name = potential_name

                            if detected_name:
                                clean_name = state.clean_filename(detected_name)
                                actual_display_name = clean_name
                                state.log_msg(f"成功抓到實際戶名: {clean_name}")
                                break
                        except Exception:
                            pass
                        time.sleep(base_wait)
                else:
                    # 內頁返回按鈕已就緒，僅即時檢查一次 msgDialog，避免無彈窗時空轉 10 輪
                    try:
                        state.driver.execute_script("""
                            var b = document.getElementById('msgDialog_okBtn');
                            if (b && b.offsetParent !== null) b.click();
                        """)
                    except Exception:
                        pass

                # ================= 【第二道防線：抓到實際戶名後再次比對】 =================
                if matching_rows_count == 1:
                    safe_actual_name = actual_display_name if len(actual_display_name) < 10 else actual_display_name[:10]
                    pattern_mode1_real = os.path.join(state.base_path, actual_display_name, f"*_{stock_id_str}_{stock_name_str}.png")
                    pattern_mode2_real = os.path.join(state.base_path, f"*_{stock_id_str}_{stock_name_str}_{safe_actual_name}.png")

                    if glob.glob(pattern_mode1_real) or glob.glob(pattern_mode2_real):
                        state.log_msg(f"[{stock_id_str}] [{actual_display_name}] 圖片已存在，跳過重複截圖。")
                        state.session_results[user_id]['success_screenshot'].append(f"{report_text} (已存在跳過)")
                        try:
                            state.driver.execute_script("arguments[0].click();", state.driver.find_element(state.By.CSS_SELECTOR, 'button[onclick="back(); return false;"]'))
                        except Exception:
                            pass

                        # === 跳過重複截圖時，單次 JS 等待列表重新載入 ===
                        _wait_back_to_list(row_index, poll_wait)
                        continue
                # ===========================================================================

                voteinfo.append("unknown")
                res = screenshot(user_id, voteinfo, override_name=actual_display_name)
                if res != 0:
                    state.session_results[user_id]['fail_screenshot'].append(report_text)
                    final_return_code = 1
                else:
                    state.session_results[user_id]['success_screenshot'].append(report_text)

                try:
                    state.driver.execute_script("arguments[0].click();", state.driver.find_element(state.By.CSS_SELECTOR, 'button[onclick="back(); return false;"]'))
                except Exception:
                    pass

                # === 返回列表後單次 JS 等待表格重新載入 ===
                _wait_back_to_list(row_index, poll_wait)

            except Exception as e:
                state.log_msg(f"第 {row_index} 筆流程錯誤: {e}")
                fail_record = report_text if 'report_text' in locals() else f"{stock_id} (第 {row_index} 筆)"
                state.session_results[user_id]['fail_screenshot'].append(fail_record)
                final_return_code = 1
                continue

        return final_return_code

    except Exception as e:
        state.log_msg(f"流程錯誤: {e}")
        fail_record = locals().get('report_text', stock_id)
        state.session_results[user_id]['fail_screenshot'].append(fail_record)
        return 1


def scan_egifts_and_save(user_id):
    state.ensure_selenium()
    state.log_msg("=== 開始掃描 E-Gift 領取清單 ===")

    # 1. 確保回到總表並強制清除搜尋
    try:
        if "tc_estock_welshas" not in state.driver.current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
            time.sleep(1)

        pass_active_form()
        search_input = state.driver.find_elements(state.By.NAME, 'qryStockId')
        if search_input:
            search_input[0].clear()
            search_btn = state.driver.find_element(state.By.CSS_SELECTOR, 'a[onclick="qryByStockId();"]')
            state.driver.execute_script("arguments[0].click();", search_btn)

            # 等待表格出現
            for _ in range(100):
                time.sleep(0.05)
                if state.driver.find_elements(state.By.ID, 'stockInfo'):
                    break
    except Exception:
        pass

    user_name = state.user_name_map.get(user_id, str(user_id))
    user_egift_list = []
    page_count = 1

    # === 🌟 速度飆升的關鍵：用 JavaScript 讓瀏覽器自己秒抓資料 ===
    js_parser = """
    var results = [];
    var rows = document.querySelectorAll("table#stockInfo tr");
    for(var i=1; i<rows.length; i++){
        var tds = rows[i].querySelectorAll("td");
        if(tds.length >= 5){
            var egift = tds[4].innerText;
            if(egift.indexOf("Y") !== -1){
                var stock = tds[0].innerText.replace(/\\n/g, ' ').trim();
                var dateStr = "未知日期";
                var lines = egift.split('\\n');
                for(var j=0; j<lines.length; j++){
                    if(lines[j].indexOf('/') !== -1){
                        dateStr = lines[j].trim();
                        break;
                    }
                }
                results.push({"stock": stock, "date": dateStr});
            }
        }
    }
    return results;
    """

    while True:
        pass_active_form()

        # 1. 執行 JS，瞬間把當頁有 Y 的資料全部抓回來
        try:
            page_data = state.driver.execute_script(js_parser)
            for item in page_data:
                if item not in user_egift_list:
                    user_egift_list.append(item)
        except Exception as e:
            state.log_msg(f"掃描發生錯誤: {e}")

        # 2. 尋找下一頁按鈕並點擊
        try:
            # 記住現在的「頁碼文字」(例如：共計295筆 頁次：1/15)
            page_info = state.driver.find_elements(state.By.XPATH, "//table[@id='tbDisplayTag']//td[contains(text(), '頁次')]")
            current_page_text = page_info[0].text if page_info else ""

            next_btns = state.driver.find_elements(
                state.By.XPATH,
                "//a[contains(text(),'下一頁') or contains(text(),'下頁')] | //img[@alt='下一頁' or @alt='下頁'] | //input[@value='下一頁' or @value='下頁']",
            )

            found_next = False
            for btn in next_btns:
                if btn.is_displayed():
                    btn_class = btn.get_attribute("class") or ""
                    parent_class = ""
                    try:
                        parent_class = btn.find_element(state.By.XPATH, "..").get_attribute("class") or ""
                    except Exception:
                        pass

                    if "disable" not in btn_class.lower() and "disable" not in parent_class.lower():
                        state.driver.execute_script("arguments[0].click();", btn)
                        found_next = True
                        page_count += 1
                        state.log_msg(f"翻至第 {page_count} 頁...")

                        # === 🌟 智慧等待：不要死等，只要頁碼文字一變，就馬上跳出繼續抓 ===
                        for _ in range(50):  # 最多等 5 秒
                            time.sleep(0.1)
                            new_page_info = state.driver.find_elements(state.By.XPATH, "//table[@id='tbDisplayTag']//td[contains(text(), '頁次')]")
                            new_text = new_page_info[0].text if new_page_info else ""
                            if new_text != current_page_text:
                                break  # 頁碼變了，代表下一頁載入完成了，馬上開抓！
                        break

            if not found_next:
                break
        except Exception:
            break

    # 依照日期升冪排序
    user_egift_list = sorted(user_egift_list, key=lambda x: x['date'])

    # 存入全域紀錄中
    state.all_egift_records[user_name] = user_egift_list

    # 產出實體檔案
    generate_combined_egift_file()

    state.log_msg(f"✅ {user_name} 的 E-Gift 掃描完畢，共 {len(user_egift_list)} 筆，已合併更新至清單！")
