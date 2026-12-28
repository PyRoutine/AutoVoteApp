import os
import io
import re
import glob
import time
import base64
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor
from modules import state
from modules.storage import generate_combined_egift_file
from modules.tdcc_browser import pass_active_form

_save_executor = ThreadPoolExecutor(max_workers=2)
_save_futures_lock = threading.Lock()
_pending_save_futures = []


def _write_png_bytes(file_path, data):
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    with open(file_path, "wb") as f:
        f.write(data)


def flush_screenshot_saves():
    """等待所有背景寫檔中的截圖落盤完成。"""
    global _pending_save_futures
    with _save_futures_lock:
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
            with _save_futures_lock:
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


def _ensure_session_result_bucket(user_id):
    state.ensure_session_result_bucket(user_id)


def _process_single_row_screenshot(user_id, stock_id, row_index, matching_rows_count, base_wait, poll_wait, name_suffix_index=None):
    """處理列表頁第 row_index 列的截圖邏輯（由單筆搜尋與列表批次截圖共用）。
    回傳值：0=成功/略過（已存在或 E-Gift）, 1=錯誤, 2=未投票或無法進入內頁。
    """
    if name_suffix_index is None:
        name_suffix_index = row_index

    rows = state.driver.find_elements(state.By.TAG_NAME, 'tr')
    if row_index >= len(rows):
        state.log_msg(f"第 {row_index} 筆無法定位 (可能表格未載入完整)")
        return 1

    current_row = rows[row_index]
    row_status_text = current_row.text

    if "未投票" in row_status_text:
        state.log_msg(f"[{stock_id}] 第 {name_suffix_index} 筆狀態為「未投票」，跳過截圖任務。")
        state.append_session_result(user_id, 'fail_screenshot', f"{stock_id} (未投票)")
        return 2

    tds = current_row.find_elements(state.By.TAG_NAME, 'td')
    if len(tds) >= 5:
        egift_text = tds[4].text.strip()
        if "Y" in egift_text:
            state.increment_egift_count(1)
            state.log_msg(f"[{stock_id}] 第 {name_suffix_index} 筆符合 E-Gift 資格，跳過截圖！")
            report_text = f"{stock_id} (E-Gift免截圖)"
            state.append_session_result(user_id, 'success_screenshot', report_text)
            return 0

    parts = row_status_text.split(" ")
    voteinfo = parts[0:2]

    # === 🌟 檔名與重複檢測優化 ===
    if matching_rows_count > 1:
        voteinfo[1] = f"{voteinfo[1]}-{name_suffix_index}"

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
            state.append_session_result(user_id, 'success_screenshot', f"{report_text} (已存在跳過)")
            return 0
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
        state.log_msg(f"[{stock_id}] 第 {name_suffix_index} 筆進入內頁失敗，跳過截圖")
        state.append_session_result(user_id, 'fail_screenshot', report_text)
        return 2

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
            state.append_session_result(user_id, 'success_screenshot', f"{report_text} (已存在跳過)")
            try:
                state.driver.execute_script("arguments[0].click();", state.driver.find_element(state.By.CSS_SELECTOR, 'button[onclick="back(); return false;"]'))
            except Exception:
                pass

            # === 跳過重複截圖時，單次 JS 等待列表重新載入 ===
            _wait_back_to_list(row_index, poll_wait)
            return 0
    # ===========================================================================

    voteinfo.append("unknown")
    res = screenshot(user_id, voteinfo, override_name=actual_display_name)
    row_code = 0
    if res != 0:
        state.append_session_result(user_id, 'fail_screenshot', report_text)
        row_code = 1
    else:
        state.append_session_result(user_id, 'success_screenshot', report_text)

    try:
        state.driver.execute_script("arguments[0].click();", state.driver.find_element(state.By.CSS_SELECTOR, 'button[onclick="back(); return false;"]'))
    except Exception:
        pass

    # === 返回列表後單次 JS 等待表格重新載入 ===
    _wait_back_to_list(row_index, poll_wait)
    return row_code


def auto_screenshot(user_id, stock_id):
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    _ensure_session_result_bucket(user_id)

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
            state.append_session_result(user_id, 'fail_screenshot', stock_id)
            return 2

        final_return_code = 0

        for row_index in range(1, matching_rows_count + 1):
            try:
                row_code = _process_single_row_screenshot(
                    user_id, stock_id, row_index, matching_rows_count, base_wait, poll_wait, name_suffix_index=row_index
                )
                if row_code == 1:
                    final_return_code = 1
                elif row_code == 2 and final_return_code == 0:
                    final_return_code = 2
            except Exception as e:
                state.log_msg(f"第 {row_index} 筆流程錯誤: {e}")
                state.append_session_result(user_id, 'fail_screenshot', f"{stock_id} (第 {row_index} 筆)")
                final_return_code = 1
                continue

        return final_return_code

    except Exception as e:
        state.log_msg(f"流程錯誤: {e}")
        state.append_session_result(user_id, 'fail_screenshot', stock_id)
        return 1


_JS_SCAN_LIST_PAGE_ROWS = """
var rows = document.querySelectorAll('tr');
var items = [];
for (var i = 1; i < rows.length; i++) {
    var tds = rows[i].querySelectorAll('td');
    if (tds.length < 2) continue;
    var txt = (rows[i].innerText || '').trim();
    if (!txt) continue;
    var parts = txt.split(/\\s+/);
    var sid = parts[0] || '';
    if (!sid || !/^\\d+$/.test(sid)) continue;
    var hasQuery = false;
    var links = rows[i].querySelectorAll('a');
    for (var j = 0; j < links.length; j++) {
        if ((links[j].textContent || '').indexOf('查詢') !== -1) {
            hasQuery = true;
            break;
        }
    }
    var egift = (tds.length >= 5 && (tds[4].innerText || '').indexOf('Y') !== -1);
    items.push({
        rowIndex: i,
        stockId: sid,
        hasQuery: hasQuery,
        isUnvoted: txt.indexOf('未投票') !== -1,
        isEgift: egift
    });
}
return items;
"""


def _scan_current_list_page():
    """單次 JS 掃描當前列表頁的所有股票列，回傳 {stock_id: [row_dict, ...]}。"""
    try:
        items = state.driver.execute_script(_JS_SCAN_LIST_PAGE_ROWS) or []
    except Exception:
        return {}
    by_stock = {}
    for item in items:
        sid = str(item.get("stockId") or "").strip()
        if sid:
            by_stock.setdefault(sid, []).append(item)
    return by_stock


def batch_auto_screenshot(user_id, stock_ids, on_item_done=None):
    """批次截圖優化：先直接截取當前列表頁已出現的單場股票（免逐筆搜尋重載），
    同代號多場股東會或不在當頁的剩餘代號則回退至 auto_screenshot() 精準搜尋。
    回傳 {stock_id: return_code}。
    """
    state.ensure_selenium()
    try:
        state.driver.implicitly_wait(0)
    except Exception:
        pass

    _ensure_session_result_bucket(user_id)

    ordered_ids = list(dict.fromkeys(str(s).strip() for s in stock_ids if str(s).strip()))
    results = {}
    if not ordered_ids:
        return results

    base_wait = 0.1 * state.shot_speed
    poll_wait = min(0.05, max(0.03, base_wait))
    remaining = list(ordered_ids)

    try:
        pass_active_form()
        current_url = ""
        try:
            current_url = state.driver.current_url or ""
        except Exception:
            pass

        if "tc_estock_welshas" not in current_url:
            state.driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")

        try:
            state.driver.execute_script("document.body.style.zoom = '100%'")
        except Exception:
            pass

        for _ in range(100):
            try:
                if state.driver.find_elements(state.By.NAME, 'qryStockId'):
                    break
            except Exception:
                pass
            time.sleep(poll_wait)

        page_map = _scan_current_list_page()
        # 僅對「當頁唯一出現」的待截圖代號走免搜尋直截；同代號多筆列（多場股東會）留給精準搜尋確保 -1/-2 編號一致
        direct_candidates = [sid for sid in ordered_ids if len(page_map.get(sid, [])) == 1]

        if direct_candidates:
            state.log_msg(f"列表頁直接命中 {len(direct_candidates)}/{len(ordered_ids)} 檔股票，免搜尋直接截圖...")

        for sid in direct_candidates:
            # 每次處理前重新掃描當頁以取得最新 rowIndex（防止 back() 後 DOM 變動）
            fresh_map = _scan_current_list_page()
            matched_rows = fresh_map.get(sid, [])
            if len(matched_rows) != 1:
                # 若返回後當頁已改變或找不到，留給後續精準搜尋處理
                continue

            row_index = matched_rows[0]["rowIndex"]
            try:
                state.log_msg(f"[免搜尋直截] 處理股票: {sid}")
                row_code = _process_single_row_screenshot(
                    user_id, sid, row_index, matching_rows_count=1,
                    base_wait=base_wait, poll_wait=poll_wait, name_suffix_index=1,
                )
            except Exception as e:
                state.log_msg(f"[{sid}] 列表直截發生異常 ({e})，改由精準搜尋重試...")
                continue

            results[sid] = row_code
            if sid in remaining:
                remaining.remove(sid)
            if on_item_done is not None:
                on_item_done(sid, row_code)

    except Exception as e:
        state.log_msg(f"列表批次截圖初始化異常 ({e})，改走標準逐筆搜尋流程。")

    # 剩餘不在當頁（或同代號多場股東會）的股票，走原本的 auto_screenshot 精準搜尋
    for sid in remaining:
        code = auto_screenshot(user_id, sid)
        results[sid] = code
        if on_item_done is not None:
            on_item_done(sid, code)

    return results


_JS_EGIFT_FETCH_ALL = """
var done = arguments[arguments.length - 1];
(async function() {
    function cellTextWithBreaks(targetDoc, el) {
        var html = (el.innerHTML || '').replace(/<br\\s*\\/?>/gi, '\\n').replace(/<\\/(div|p|li|tr)>/gi, '\\n');
        var tmp = targetDoc.createElement('div');
        tmp.innerHTML = html;
        return (tmp.textContent || '').replace(/\\r/g, '');
    }

    function parseEgiftsFromDoc(doc) {
        var results = [];
        var rows = doc.querySelectorAll('table#stockInfo tr');
        for (var i = 1; i < rows.length; i++) {
            var tds = rows[i].querySelectorAll('td');
            if (tds.length >= 5) {
                var egift = cellTextWithBreaks(doc, tds[4]);
                if (egift.indexOf('Y') !== -1) {
                    var stock = cellTextWithBreaks(doc, tds[0]).replace(/\\s+/g, ' ').trim();
                    var dateStr = '未知日期';
                    var dateMatch = egift.match(/\\d{2,4}\\/\\d{1,2}\\/\\d{1,2}/);
                    if (dateMatch) {
                        dateStr = dateMatch[0];
                    } else {
                        var lines = egift.split('\\n');
                        for (var j = 0; j < lines.length; j++) {
                            if (lines[j].indexOf('/') !== -1) {
                                dateStr = lines[j].trim();
                                break;
                            }
                        }
                    }
                    results.push({ stock: stock, date: dateStr });
                }
            }
        }
        return results;
    }

    function getPageInfo(doc) {
        var td = doc.querySelector('table#tbDisplayTag');
        if (!td) return null;
        var m = (td.textContent || '').match(/頁次\\s*[:：]?\\s*(\\d+)\\s*\\/\\s*(\\d+)/);
        if (!m) return null;
        return { current: parseInt(m[1], 10), total: parseInt(m[2], 10) };
    }

    var page1Info = getPageInfo(document);
    var page1Items = parseEgiftsFromDoc(document);
    if (!page1Info || page1Info.total <= 1) {
        return done({ ok: true, mode: 'single', totalPages: page1Info ? page1Info.total : 1, items: page1Items });
    }
    if (page1Info.current !== 1) {
        return done({ ok: false, reason: 'not_on_page_1', items: page1Items });
    }

    var totalPages = page1Info.total;
    var strategy = null;
    var urlTemplate = null;
    var postMeta = null;

    // 策略 A：檢查 tbDisplayTag 內是否有真實 GET 分頁連結 (例如 d-xxxx-p=2 或 pageNo=2)
    var tagTable = document.querySelector('table#tbDisplayTag');
    var links = tagTable ? tagTable.querySelectorAll('a[href]') : [];
    for (var k = 0; k < links.length; k++) {
        var a = links[k];
        var txt = (a.textContent || '').trim();
        var rawHref = (a.getAttribute('href') || '').trim();
        if (!rawHref || rawHref.indexOf('javascript:') === 0 || rawHref === '#') continue;
        if (txt === '2' || txt.indexOf('下一頁') !== -1 || txt.indexOf('下頁') !== -1) {
            try {
                var u = new URL(rawHref, window.location.href);
                var matchedParam = null;
                u.searchParams.forEach(function(val, key) {
                    if (!matchedParam && val === '2' && (/^stockInfo$/i.test(key) || /^d-.*-p$/i.test(key) || /page/i.test(key))) {
                        matchedParam = key;
                    }
                });
                if (!matchedParam && txt === '2') {
                    u.searchParams.forEach(function(val, key) {
                        if (!matchedParam && val === '2' && key !== 'top') {
                            matchedParam = key;
                        }
                    });
                }
                if (matchedParam) {
                    strategy = 'get';
                    urlTemplate = { base: u.toString(), param: matchedParam };
                    break;
                }
            } catch (e) {}
        }
    }

    // 策略 B：檢查表單 POST 分頁（含既有 hidden 欄位與 CSRF token）
    if (!strategy) {
        var qryInput = document.querySelector('[name="qryStockId"]');
        var form = qryInput ? qryInput.form : document.querySelector('form');
        if (form) {
            var pageField = form.querySelector('input[name="pageNo"], input[name="currentPage"], input[name="nowPage"], input[name="page"], input[name="pageNum"]');
            if (pageField && pageField.name) {
                var actionUrl = form.getAttribute('action') || window.location.href;
                var resolvedAction = new URL(actionUrl, window.location.href).toString();
                var baseEntries = [];
                var fd = new FormData(form);
                fd.forEach(function(v, k) {
                    if (typeof v === 'string') baseEntries.push([k, v]);
                });
                strategy = 'post';
                postMeta = { action: resolvedAction, field: pageField.name, entries: baseEntries };
            }
        }
    }

    if (!strategy) {
        return done({ ok: false, reason: 'no_fetch_strategy', items: page1Items });
    }

    var parser = new DOMParser();

    async function fetchPage(pageNum) {
        var resp;
        if (strategy === 'get') {
            var u = new URL(urlTemplate.base);
            u.searchParams.set(urlTemplate.param, String(pageNum));
            resp = await fetch(u.toString(), { credentials: 'same-origin' });
        } else {
            var params = new URLSearchParams();
            var replaced = false;
            for (var idx = 0; idx < postMeta.entries.length; idx++) {
                var k = postMeta.entries[idx][0];
                var v = postMeta.entries[idx][1];
                if (k === postMeta.field) {
                    params.append(k, String(pageNum));
                    replaced = true;
                } else {
                    params.append(k, v);
                }
            }
            if (!replaced) params.append(postMeta.field, String(pageNum));
            resp = await fetch(postMeta.action, {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: params.toString()
            });
        }
        if (!resp || !resp.ok) return { ok: false, reason: 'http_' + (resp ? resp.status : 'err') };
        var html = await resp.text();
        var doc = parser.parseFromString(html, 'text/html');
        if (!doc.querySelector('table#stockInfo')) return { ok: false, reason: 'missing_stockInfo' };
        var info = getPageInfo(doc);
        if (!info || info.current !== pageNum) {
            return { ok: false, reason: 'page_mismatch_' + (info ? info.current : 'none') };
        }
        return { ok: true, items: parseEgiftsFromDoc(doc) };
    }

    // 先探測第 2 頁，確認 Session / 參數 / CSRF 有效才批次抓後續頁
    var probe = await fetchPage(2);
    if (!probe.ok) {
        return done({ ok: false, reason: 'probe_failed_' + probe.reason, items: page1Items });
    }

    var allItems = page1Items.concat(probe.items);
    var batchSize = (arguments.length > 1 && typeof arguments[0] === 'number' && arguments[0] >= 1) ? Math.floor(arguments[0]) : 3;
    for (var p = 3; p <= totalPages; p += batchSize) {
        var batch = [];
        for (var q = p; q < p + batchSize && q <= totalPages; q++) {
            batch.push(fetchPage(q));
        }
        var batchRes = await Promise.all(batch);
        for (var r = 0; r < batchRes.length; r++) {
            if (!batchRes[r].ok) {
                return done({ ok: false, reason: 'batch_failed_' + batchRes[r].reason, items: page1Items });
            }
            allItems = allItems.concat(batchRes[r].items);
        }
        if (p + batchSize <= totalPages) {
            await new Promise(function(resolve) { setTimeout(resolve, 60); });
        }
    }

    return done({ ok: true, mode: strategy, totalPages: totalPages, items: allItems });
})().catch(function(err) {
    done({ ok: false, reason: 'exception_' + String(err) });
});
"""


def _try_fetch_all_egifts():
    """嘗試使用同 Session fetch() + DOMParser 一次掃描全部 E-Gift 分頁，
    若不支援或探測驗證未通過則回傳 None 以自動退回逐頁點擊模式。
    多帳號並行時自動收斂為單頁依序 fetch（batch_size=1）以降低瞬間併發請求數。
    """
    try:
        state.driver.set_script_timeout(30)
    except Exception:
        pass
    batch_size = 1 if getattr(state, "active_parallel_workers", 1) > 1 else 3
    try:
        res = state.driver.execute_async_script(_JS_EGIFT_FETCH_ALL, batch_size)
    except Exception as e:
        state.log_msg(f"E-Gift fetch 模式執行失敗 ({e})，改用逐頁點擊模式...")
        return None

    if isinstance(res, dict) and res.get("ok"):
        mode = res.get("mode", "fetch")
        total_pages = res.get("totalPages", 1)
        items = res.get("items") or []
        state.log_msg(f"⚡ E-Gift 同 Session fetch 掃描成功 ({mode}，共 {total_pages} 頁)")
        return items

    reason = res.get("reason", "unknown") if isinstance(res, dict) else "invalid_response"
    state.log_msg(f"E-Gift fetch 探測未套用 ({reason})，自動退回逐頁點擊掃描...")
    return None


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

    # 2. 優先嘗試同 Session fetch() + DOMParser 批次掃描（失敗自動無縫退回逐頁點擊）
    pass_active_form()
    fetched_items = _try_fetch_all_egifts()
    if fetched_items is not None:
        for item in fetched_items:
            if item not in user_egift_list:
                user_egift_list.append(item)
    else:
        page_count = 1

        # === 🌟 退回模式：用 JavaScript 逐頁抓取 ===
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
    with state.results_lock:
        state.all_egift_records[user_name] = user_egift_list

    # 產出實體檔案
    generate_combined_egift_file()

    state.log_msg(f"✅ {user_name} 的 E-Gift 掃描完畢，共 {len(user_egift_list)} 筆，已合併更新至清單！")
