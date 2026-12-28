import os
import json
import datetime
from modules import state
from modules.security import encrypt_data, decrypt_data, get_anonymous_dirname


def load_config_from_disk():
    conf_path = os.path.join(state.CONFIG_DIR, 'program_setting.conf')
    vote_conf_path = os.path.join(state.CONFIG_DIR, 'vote_setting.conf')

    if not isinstance(state.saved_sites, dict):
        state.saved_sites = {}

    if os.path.exists(conf_path):
        try:
            with open(conf_path, 'r', encoding='utf8') as f:
                content = f.read()
                for line in content.split('\n'):
                    if "screenshot_mode:::" in line:
                        state.screenshot_mode = int(line.split(":::")[1])
                    if "name_source_mode:::" in line:
                        state.name_source_mode = int(line.split(":::")[1])
                    if "vote_speed:::" in line:
                        state.vote_speed = float(line.split(":::")[1])
                    if "shot_speed:::" in line:
                        state.shot_speed = float(line.split(":::")[1])
                    if "parallel_workers:::" in line:
                        state.parallel_workers = state.clamp_parallel_workers(line.split(":::")[1].strip())
                    if "login_type:::" in line:
                        state.login_type = line.split(":::")[1]
                    if "disclaimer_agreed:::" in line:
                        state.disclaimer_agreed = (line.split(":::")[1].strip() == 'True')
                    if "main_window_geom:::" in line:
                        state.main_window_geom = line.split(":::")[1].strip()
                    if "ui_geom_ver:::" in line:
                        try:
                            state.ui_geom_ver = int(line.split(":::")[1].strip())
                        except Exception:
                            pass
                    if "disc_window_geom:::" in line:
                        state.disc_window_geom = line.split(":::")[1].strip()
                    if "join_draw:::" in line:
                        state.join_draw = (line.split(":::")[1].strip() == 'True')
                    if "ignore_update_until:::" in line:
                        state.ignore_update_until = float(line.split(":::")[1])
                    if "update_channel:::" in line:
                        ch = line.split(":::")[1].strip().lower()
                        if ch in (state.CHANNEL_STABLE, state.CHANNEL_BETA):
                            state.update_channel = ch
                    if "pane_sash_pos:::" in line:
                        state.pane_sash_pos = int(line.split(":::")[1])
                    if "browser_choice:::" in line:
                        state.browser_choice = line.split(":::")[1].strip()
                    if "last_selected_site:::" in line:
                        state.last_selected_site = line.split(":::")[1].strip()
                    if "saved_sites_enc:::" in line:
                        try:
                            dec = decrypt_data(line.split(":::")[1])
                            if dec:
                                state.saved_sites = json.loads(dec)
                        except Exception:
                            pass
                    elif "saved_sites:::" in line:
                        try:
                            state.saved_sites = json.loads(line.split(":::")[1])
                        except Exception:
                            state.saved_sites = {}
                    if "user_accounts:::" in line:
                        try:
                            dec = decrypt_data(line.split(":::")[1])
                            if dec:
                                state.user_accounts = json.loads(dec)
                        except Exception:
                            pass
                    if "shareholderIDs:::" in line and not state.user_accounts:
                        try:
                            dec = decrypt_data(line.split(":::")[1])
                            if dec:
                                old_ids = dec.split("|/|")
                                state.user_accounts = [
                                    {'name': f'帳號{i+1}', 'id': x.strip(), 'login_type': state.login_type}
                                    for i, x in enumerate(old_ids) if x.strip()
                                ]
                        except Exception:
                            pass
        except Exception:
            pass

    if os.path.exists(vote_conf_path):
        try:
            with open(vote_conf_path, 'r', encoding='utf8') as f:
                content = f.read()
                for line in content.split('\n'):
                    if "default:::" in line:
                        state.default_vote = line.split(":::")[1]
                    if "manual_vote:::" in line:
                        state.manual_vote = (line.split(":::")[1] == 'True')
                    if "accept:::" in line:
                        state.accept_list = [k for k in line.split(":::")[1].split("|/|") if k]
                    if "opposite:::" in line:
                        state.opposite_list = [k for k in line.split(":::")[1].split("|/|") if k]
                    if "abstain:::" in line:
                        state.abstain_list = [k for k in line.split(":::")[1].split("|/|") if k]
        except Exception:
            pass


def save_config_to_disk():
    state.ui_geom_ver = state.UI_GEOM_VERSION
    if not os.path.exists(state.CONFIG_DIR):
        os.makedirs(state.CONFIG_DIR, exist_ok=True)
    conf_path = os.path.join(state.CONFIG_DIR, 'program_setting.conf')

    with open(conf_path, 'w', encoding='utf8') as f:
        f.write(f"screenshot_mode:::{state.screenshot_mode}\n")
        f.write(f"name_source_mode:::{state.name_source_mode}\n")
        f.write(f"vote_speed:::{state.vote_speed}\n")
        f.write(f"shot_speed:::{state.shot_speed}\n")
        f.write(f"parallel_workers:::{state.clamp_parallel_workers(state.parallel_workers)}\n")
        f.write(f"login_type:::{state.login_type}\n")
        f.write(f"disclaimer_agreed:::{state.disclaimer_agreed}\n")
        f.write(f"main_window_geom:::{state.main_window_geom}\n")
        f.write(f"ui_geom_ver:::{state.UI_GEOM_VERSION}\n")
        f.write(f"disc_window_geom:::{state.disc_window_geom}\n")
        f.write(f"join_draw:::{state.join_draw}\n")
        f.write(f"ignore_update_until:::{state.ignore_update_until}\n")
        f.write(f"update_channel:::{state.update_channel}\n")
        f.write(f"pane_sash_pos:::{state.pane_sash_pos}\n")
        f.write(f"browser_choice:::{state.browser_choice}\n")
        f.write(f"last_selected_site:::{state.last_selected_site}\n")
        encrypted_sites = encrypt_data(json.dumps(state.saved_sites, ensure_ascii=False))
        f.write(f"saved_sites_enc:::{encrypted_sites}\n")
        encrypted_acc = encrypt_data(json.dumps(state.user_accounts, ensure_ascii=False))
        f.write(f"user_accounts:::{encrypted_acc}\n")
        f.write("hash:::SECURE_ENCRYPTED_V4\n")
    state.log_msg("設定已儲存。")


def write_voteinfolist(voteinfolist=None, user_id=None):
    target = state.voteinfolist if voteinfolist is None else voteinfolist
    with state.io_lock:
        base = os.path.join(state.CONFIG_DIR, "queue_data")
        if not os.path.exists(base):
            os.makedirs(base, exist_ok=True)
        with state.results_lock:
            if user_id is not None:
                if user_id not in target:
                    return
                raw_data = target[user_id]
                items = [(user_id, list(raw_data) if isinstance(raw_data, list) else dict(raw_data))]
            else:
                items = [
                    (uid, list(data) if isinstance(data, list) else dict(data))
                    for uid, data in target.items()
                ]
        for uid, stock_data in items:
            safe_dirname = get_anonymous_dirname(uid)
            user_path = os.path.join(base, safe_dirname)
            if not os.path.exists(user_path):
                os.makedirs(user_path, exist_ok=True)
            with open(os.path.join(user_path, "pending_queue.txt"), 'w', encoding='utf-8') as f:
                if isinstance(stock_data, list):
                    f.writelines([f"{sid},0\n" for sid in stock_data])
                else:
                    f.writelines([f"{sid},{count}\n" for sid, count in stock_data.items()])


def generate_combined_egift_file():
    # 設定存檔路徑為程式執行的相同資料夾，檔名固定
    exe_dir = state.get_executable_dir()
    file_path = os.path.join(exe_dir, "E-Gift領取清單.txt")

    try:
        with state.results_lock:
            records_snapshot = {k: list(v) for k, v in state.all_egift_records.items()}
        with state.io_lock:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write("=== E-Gift 領取清單 ===\n")
                f.write(f"最後更新時間: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write("=" * 40 + "\n\n")

                if not records_snapshot:
                    f.write("目前尚無任何 E-Gift 紀錄。\n")
                    return

                # 依序寫入每個戶名的資料
                for user_name, egifts in records_snapshot.items():
                    f.write(f"【 戶名：{user_name} 】\n")
                    f.write("-" * 40 + "\n")
                    if egifts:
                        for item in egifts:
                            f.write(f"{item['stock']} - 開始領取日: {item['date']}\n")
                    else:
                        f.write("無符合資格的項目。\n")
                    f.write("\n")  # 戶名之間的空行
    except Exception as e:
        state.log_msg(f"儲存合併 E-Gift 清單失敗: {e}")


def read_voteinfolist(voteinfolist=None):
    target = state.voteinfolist if voteinfolist is None else voteinfolist
    base = os.path.join(state.CONFIG_DIR, "queue_data")
    if not os.path.exists(base):
        return
    for acc in state.user_accounts:
        uid = acc['id']
        if not uid:
            continue
        safe_dirname = get_anonymous_dirname(uid)
        user_path = os.path.join(base, safe_dirname)
        file_path = os.path.join(user_path, "pending_queue.txt")
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                stocks_dict = {}
                for line in f.readlines():
                    line = line.strip()
                    if not line:
                        continue
                    if ',' in line:
                        parts = line.split(',')
                        stocks_dict[parts[0]] = int(parts[1])
                    else:
                        stocks_dict[line] = 0
                if stocks_dict:
                    target[uid] = stocks_dict


def generate_session_report(start_t=None, end_t=None, count=0):
    try:
        log_dir = "Log"
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)

        file_name = f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_自動化任務報告.txt"
        report_name = os.path.join(log_dir, file_name)

        def chunks(lst, n):
            for i in range(0, len(lst), n):
                yield lst[i:i + n]

        with open(report_name, "w", encoding="utf-8") as f:
            f.write("=== 股東e票通 - 自動化任務報告 ===\n")
            f.write(f"時間: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")

            # --- 新增：速率與環境紀錄 ---
            try:
                from __version__ import CURRENT_VERSION as _rpt_ver
            except Exception:
                _rpt_ver = "unknown"
            f.write(f"【執行環境設定】\n")
            f.write(f"  - 程式版本: v{_rpt_ver} (頻道: {state.update_channel})\n")
            f.write(f"  - 登入方式: 依各帳號設定獨立切換\n")
            f.write(f"  - 多帳號並行數: {state.clamp_parallel_workers(state.parallel_workers)}\n")
            f.write(f"  - 投票操作速率: {state.vote_speed}\n")
            f.write(f"  - 截圖等待速率: {state.shot_speed}\n")
            # --------------------------

            if start_t and end_t:
                total_seconds = end_t - start_t
                avg_seconds = total_seconds / count if count > 0 else 0
                f.write(f"總耗時: {total_seconds:.2f} 秒\n")
                f.write(f"處理家數: {count}\n")
                f.write(f"平均每間耗時: {avg_seconds:.2f} 秒\n")
            f.write("\n")

            for uid, res in state.session_results.items():
                d_name = state.user_name_map.get(uid, uid)
                f.write(f"【帳號: {d_name} ({uid})】\n")
                f.write(f"  - 成功投票/撤銷: {len(res.get('success', []))}\n")
                if res.get('success', []):
                    for chunk in chunks(res['success'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                succ_shots = res.get('success_screenshot', [])
                f.write(f"  - 截圖成功: {len(succ_shots)}\n")
                if succ_shots:
                    for chunk in chunks(succ_shots, 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write(f"  - 截圖失敗: {len(res.get('fail_screenshot', []))}\n")
                if res.get('fail_screenshot', []):
                    for chunk in chunks(res['fail_screenshot'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write(f"  - 失敗項目: {len(res.get('fail_vote', []))}\n")
                if res.get('fail_vote', []):
                    for chunk in chunks(res['fail_vote'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write("-" * 30 + "\n")

            f.write("\n\n==========================================\n")
            f.write("           詳細執行歷程          \n")
            f.write("==========================================\n")
            for line in state.execution_logs:
                f.write(line + "\n")

        state.execution_logs.clear()

        state.log_msg(f"報告與詳細歷程已產生: {report_name}")
    except Exception as e:
        state.log_msg(f"報告產生失敗: {e}")
