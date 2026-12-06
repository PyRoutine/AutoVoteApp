import os
import hashlib
import base64
import subprocess
import threading
import uuid


# --- 更嚴謹的硬體金鑰衍生演算法 (與 tkinter 載入並行預熱) ---
def get_hw_key():
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        cmd = 'wmic baseboard get serialnumber'
        output = subprocess.check_output(cmd, shell=True, creationflags=creation_flags).decode(errors='ignore')
        hw_id = output.split('\n')[1].strip()

        if not hw_id or "To be filled" in hw_id or "None" in hw_id:
            cmd = 'wmic cpu get processorid'
            output = subprocess.check_output(cmd, shell=True, creationflags=creation_flags).decode(errors='ignore')
            hw_id = output.split('\n')[1].strip()

        if not hw_id or "To be filled" in hw_id or "None" in hw_id:
            hw_id = str(uuid.getnode())

    except Exception:
        try:
            hw_id = str(uuid.getnode())
        except Exception:
            hw_id = "Default_Fallback_Seed_12345"

    # 加入 Salt 與 10萬次迭代增加破解難度 (使用標準庫 hashlib 與 cryptography PBKDF2HMAC 完全等價)
    salt = b'TDCC_AutoVote_Secure_Salt_V4'
    derived = hashlib.pbkdf2_hmac('sha256', hw_id.encode(), salt, 100000, dklen=32)
    return base64.urlsafe_b64encode(derived)


_cipher_instance = None
_cipher_ready = threading.Event()
_cipher_started = False
_cipher_start_lock = threading.Lock()


def _init_cipher_bg():
    global _cipher_instance
    try:
        from cryptography.fernet import Fernet
        _cipher_instance = Fernet(get_hw_key())
    finally:
        _cipher_ready.set()


def start_cipher_prewarm():
    global _cipher_started
    if _cipher_started:
        return
    with _cipher_start_lock:
        if _cipher_started:
            return
        _cipher_started = True
        threading.Thread(target=_init_cipher_bg, daemon=True).start()


def get_cipher():
    if not _cipher_started:
        start_cipher_prewarm()
    _cipher_ready.wait()
    return _cipher_instance


def encrypt_data(data_str):
    if not data_str:
        return ""
    return get_cipher().encrypt(data_str.encode()).decode()


def decrypt_data(encrypted_str):
    if not encrypted_str:
        return ""
    try:
        return get_cipher().decrypt(encrypted_str.encode()).decode()
    except Exception:
        return ""


def get_anonymous_dirname(user_id):
    if not user_id:
        return "unknown"
    return hashlib.sha256(user_id.encode()).hexdigest()


# --- 路徑處理函數 ---
def get_app_data_path():
    app_data = os.getenv('APPDATA')
    if not app_data:
        app_data = os.path.expanduser("~")
    config_dir = os.path.join(app_data, "TDCC_AutoVote_Configs")
    if not os.path.exists(config_dir):
        os.makedirs(config_dir)
    return config_dir
