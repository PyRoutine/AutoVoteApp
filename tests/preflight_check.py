"""AutoVoteApp 打包前與 CI 防呆自檢腳本。

用法：
    python tests/preflight_check.py                    # 預設：完整檢查（含雙版本 GUI 啟動冒煙）
    python tests/preflight_check.py --channel beta     # 開發版打包前檢查
    python tests/preflight_check.py --channel stable   # 正式版打包前檢查（強制檢查位於 main 分支且工作區乾淨）
    python tests/preflight_check.py --skip-gui         # 無螢幕環境（CI）略過 Tkinter 視窗啟動測試
"""

import argparse
import os
import py_compile
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# CI 環境未納入 __version__.py 時提供暫時版號，避免匯入失敗
try:
    import __version__  # noqa: F401
except ImportError:
    _stub = types.ModuleType("__version__")
    _stub.CURRENT_VERSION = "5.5-beta.0"
    sys.modules["__version__"] = _stub


CHECK_CHANNEL = None  # "stable" | "beta" | None
SKIP_GUI = False


class PreflightTests(unittest.TestCase):
    def test_01_py_compile_all_sources(self):
        """所有公開原始碼皆可通過 Python 語法編譯。"""
        py_files = [
            ROOT / "AutoVote.py",
            ROOT / "AutoVoteLite.py",
        ]
        py_files.extend(sorted((ROOT / "modules").glob("*.py")))
        py_files.extend(sorted((ROOT / "tests").glob("*.py")))

        for path in py_files:
            self.assertTrue(path.exists(), f"找不到必要檔案：{path}")
            py_compile.compile(str(path), doraise=True)

    def test_02_version_sorting_and_beta_detection(self):
        """版本號排序與開發版識別規則正確（正式版永遠高於同主版號 beta）。"""
        from modules import state
        from modules.updater import parse_version

        ordered = ["5.4", "5.5-beta.1", "5.5-beta.2", "5.5-beta.10", "5.5", "5.6-beta.1", "5.6"]
        parsed = [parse_version(v) for v in ordered]
        self.assertEqual(parsed, sorted(parsed), f"版本排序錯誤：{list(zip(ordered, parsed))}")
        self.assertGreater(parse_version("5.5"), parse_version("5.5-beta.99"))
        self.assertGreater(parse_version("5.5-beta.1"), parse_version("5.4"))

        self.assertTrue(state.is_beta_version("5.5-beta.1"))
        self.assertTrue(state.is_beta_version("5.5-dev.1"))
        self.assertFalse(state.is_beta_version("5.5"))
        self.assertFalse(state.is_beta_version("5.4"))

    def test_03_updater_channel_fallback(self):
        """開發版頻道會比較 beta 與 stable 取較新者，且 beta 404 時安靜回退正式版。"""
        from modules import state, updater

        class _FakeResp:
            def __init__(self, status_code, payload=None):
                self.status_code = status_code
                self._payload = payload or {}

            def json(self):
                return self._payload

        class _FakeApp:
            def __init__(self):
                self.callbacks = []

            def after(self, _ms, fn):
                self.callbacks.append(fn)

        # 情境 A：beta 頻道遇到 version_beta.json 404，應安靜回退讀取正式版且不跳錯誤
        def _fake_get_404(url, timeout=5):
            if "version_beta.json" in url:
                return _FakeResp(404)
            return _FakeResp(200, {"version": "5.5", "url": "https://example.com/AutoVote_v5.5.exe", "notes": "stable"})

        fake_app = _FakeApp()
        fake_requests = types.SimpleNamespace(get=_fake_get_404)
        with mock.patch.dict(sys.modules, {"requests": fake_requests}), \
             mock.patch.object(updater, "_show_update_window") as mock_show:
            updater._check_for_updates_thread(
                fake_app,
                "5.4",
                "https://example.com/version.json",
                "https://example.com/version_beta.json",
                state.CHANNEL_BETA,
                auto=True,
            )
            self.assertEqual(len(fake_app.callbacks), 1)
            fake_app.callbacks[0]()
            mock_show.assert_called_once()
            self.assertEqual(mock_show.call_args[0][2], "5.5")

        # 情境 B：正式版頻道絕不抓取 beta 清單
        called_urls = []

        def _fake_get_stable_only(url, timeout=5):
            called_urls.append(url)
            return _FakeResp(200, {"version": "5.4", "url": "https://example.com/AutoVote_v5.4.exe", "notes": "ok"})

        fake_app2 = _FakeApp()
        fake_requests2 = types.SimpleNamespace(get=_fake_get_stable_only)
        with mock.patch.dict(sys.modules, {"requests": fake_requests2}):
            updater._check_for_updates_thread(
                fake_app2,
                "5.4",
                "https://example.com/version.json",
                "https://example.com/version_beta.json",
                state.CHANNEL_STABLE,
                auto=True,
            )
        self.assertTrue(all("beta" not in u for u in called_urls), f"正式版頻道不應請求 beta URL：{called_urls}")

    def test_04_storage_config_roundtrip(self):
        """設定檔讀寫（含 update_channel）在臨時目錄可正確來回保存。"""
        from modules import state, storage

        orig_dir = state.CONFIG_DIR
        orig_channel = state.update_channel
        orig_logs_len = len(state.execution_logs)
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                state.CONFIG_DIR = tmpdir
                state.update_channel = state.CHANNEL_BETA
                storage.save_config_to_disk()

                state.update_channel = state.CHANNEL_STABLE
                storage.load_config_from_disk()
                self.assertEqual(state.update_channel, state.CHANNEL_BETA)

            # 模擬英文 Windows (cp1252) 終端機，確認 log_msg 印中文不拋出 UnicodeEncodeError
            import io
            cp1252_stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
            with mock.patch.object(sys, "stdout", cp1252_stream):
                state.log_msg("設定已儲存（cp1252 測試）。")
        finally:
            state.CONFIG_DIR = orig_dir
            state.update_channel = orig_channel
            del state.execution_logs[orig_logs_len:]

    def test_05_critical_tdcc_safeguards_present(self):
        """確認關鍵 TDCC 防卡死與撤銷選憑證保護機制未被意外移除。"""
        voting_src = (ROOT / "modules" / "tdcc_voting.py").read_text(encoding="utf-8")
        browser_src = (ROOT / "modules" / "tdcc_browser.py").read_text(encoding="utf-8")
        revoke_src = (ROOT / "modules" / "tdcc_revoke.py").read_text(encoding="utf-8")
        shot_src = (ROOT / "modules" / "tdcc_screenshot.py").read_text(encoding="utf-8")

        self.assertIn("憑證簽章中", voting_src, "缺少投票頁憑證簽章防連點偵測")
        self.assertIn("elementFromPoint", voting_src, "缺少投票頁遮罩防穿透點擊檢查")
        self.assertIn("comfirmDialog_okBtn", browser_src, "缺少重複登入確認視窗自動處理")
        self.assertIn("cert_lock", browser_src, "缺少登入憑證互斥鎖保護")
        self.assertNotIn("taskkill /F /IM msedge.exe", browser_src, "不應使用全域 taskkill msedge.exe 誤殺其他實例")
        self.assertIn("_auto_select_cert_dialog", revoke_src, "缺少撤銷多帳號憑證視窗自動選取")
        self.assertIn("batch_auto_screenshot", shot_src, "缺少列表批次免搜尋截圖函式")

    def test_06_git_tracked_files_security_guard(self):
        """檢查 Git 追蹤檔案不含敏感檔、產出 EXE 或明碼 GitHub Token。"""
        git_dir = ROOT / ".git"
        if not git_dir.exists():
            self.skipTest("非 Git 目錄，略過追蹤清單檢查")

        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        tracked = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        forbidden_exact = {"build_release.py", "__version__.py", "E-Gift領取清單.txt"}
        forbidden_prefixes = ("private/", "Log/", "screenshots/", "dist/", "build/", "releases/")

        for rel in tracked:
            self.assertNotIn(rel, forbidden_exact, f"敏感／本地檔不應納入 Git：{rel}")
            self.assertFalse(rel.startswith(forbidden_prefixes), f"敏感／暫存目錄不應納入 Git：{rel}")
            self.assertFalse(rel.lower().endswith(".exe"), f"執行檔不應納入 Git：{rel}")

            full_path = ROOT / rel
            if full_path.is_file() and full_path.suffix.lower() in {".py", ".json", ".md", ".yml", ".yaml", ".txt"}:
                content = full_path.read_text(encoding="utf-8", errors="ignore")
                self.assertIsNone(
                    re.search(r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}", content),
                    f"偵測到疑似 GitHub Token 外洩於追蹤檔案：{rel}",
                )

    def test_07_branch_guard_for_stable_release(self):
        """正式版頻道打包前強制驗證位於 main 分支，防止從 dev 誤發正式版。"""
        if CHECK_CHANNEL != "stable":
            self.skipTest("非正式版發布模式，不強制要求位於 main 分支")

        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        branch = proc.stdout.strip()
        self.assertEqual(
            branch,
            "main",
            f"正式版發布只能在 main 分支執行，目前位於 '{branch}' 分支！請先由 dev 合併至 main 後再發布。",
        )

        status_proc = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        dirty = [line for line in status_proc.stdout.splitlines() if line.strip()]
        self.assertEqual(
            dirty,
            [],
            f"正式版發布前 main 分支不可有未提交的修改：\n" + "\n".join(dirty),
        )

    def test_08_dual_edition_gui_smoke(self):
        """完整版（AutoVote）與精簡版（AutoVoteLite）皆可正常初始化視窗不閃退。"""
        if SKIP_GUI:
            self.skipTest("已指定 --skip-gui，略過 Tkinter GUI 啟動冒煙測試")

        for edition in ("full", "lite"):
            code = (
                "import sys, AutoVote; "
                "from modules import state; "
                "orig = sys.stdout; "
                f"app = AutoVote.App(edition={edition!r}); "
                "app.update_idletasks(); "
                "title = app.title(); "
                "app.destroy(); "
                "sys.stdout = orig; "
                "assert title, 'empty title'; "
                "print('SMOKE_OK:', title)"
            )
            proc = subprocess.run(
                [sys.executable, "-c", code],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"{edition} 版本 GUI 啟動失敗 (rc={proc.returncode})：\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}",
            )
            self.assertIn("SMOKE_OK:", proc.stdout)


def main():
    global CHECK_CHANNEL, SKIP_GUI
    parser = argparse.ArgumentParser(description="AutoVoteApp 打包前與 CI 防呆自檢")
    parser.add_argument("--channel", choices=["stable", "beta"], default=None, help="指定發布頻道以啟用對應防呆檢查")
    parser.add_argument("--skip-gui", action="store_true", help="略過 Tkinter GUI 啟動冒煙測試（供無螢幕 CI 使用）")
    args = parser.parse_args()

    CHECK_CHANNEL = args.channel
    SKIP_GUI = args.skip_gui

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PreflightTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
