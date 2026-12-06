import os
from modules import state

VALID_LOGIN_TYPES = ["券商網路下單憑證", "自然人憑證", "行動自然人憑證"]


def create_account_template(save_dir=None):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    headers = ['姓名', '身分證', '登入方式']
    rows_data = [
        ['王小明', 'A123456789', '券商網路下單憑證'],
        ['陳大同', 'B987654321', '自然人憑證'],
        ['張小花', 'F129999950', '行動自然人憑證'],
    ]
    if save_dir is None:
        save_dir = state.get_executable_dir()
    save_path = os.path.join(save_dir, "帳號匯入範本.xlsx")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = '匯入範本'
    ws.append(headers)
    for r in rows_data:
        ws.append(r)

    header_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    header_font = Font(bold=True, color="1E293B")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for i, col in enumerate(headers):
        max_len = max([len(str(col))] + [len(str(r[i])) for r in rows_data])
        ws.column_dimensions[chr(65 + i)].width = max_len * 2.2 + 2

    wb.save(save_path)
    wb.close()
    return save_path


def parse_accounts_from_excel(file_path):
    def _cell_str(val):
        if val is None:
            return ""
        if isinstance(val, float):
            if val != val:  # NaN
                return ""
            if val.is_integer():
                return str(int(val))
        s = str(val).strip()
        return "" if s.lower() == "nan" else s

    rows = []
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".xls":
        import xlrd
        wb = xlrd.open_workbook(file_path)
        sheet = wb.sheet_by_index(0)
        for r_idx in range(sheet.nrows):
            rows.append([sheet.cell_value(r_idx, c_idx) for c_idx in range(sheet.ncols)])
    else:
        import openpyxl
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
        finally:
            wb.close()

    if not rows:
        return False, []

    first_row = [_cell_str(c) for c in rows[0]]
    has_header = ("姓名" in first_row) or ("身分證" in first_row)
    if has_header:
        name_idx = first_row.index("姓名") if "姓名" in first_row else 0
        uid_idx = first_row.index("身分證") if "身分證" in first_row else 1
        login_idx = first_row.index("登入方式") if "登入方式" in first_row else (2 if len(first_row) > 2 else None)
        data_rows = rows[1:]
    else:
        name_idx, uid_idx = 0, 1
        login_idx = 2
        data_rows = rows

    parsed_rows = []
    for row in data_rows:
        if not row or len(row) <= max(name_idx, uid_idx):
            continue
        name = _cell_str(row[name_idx])
        uid = _cell_str(row[uid_idx]).upper()
        if not name or not uid:
            continue

        if login_idx is not None and len(row) > login_idx:
            login = _cell_str(row[login_idx])
        else:
            login = "券商網路下單憑證"
        if login not in VALID_LOGIN_TYPES:
            login = "券商網路下單憑證"

        parsed_rows.append({'name': name, 'id': uid, 'login_type': login})

    return True, parsed_rows


def merge_accounts(existing_accounts, parsed_rows):
    imported_count = 0
    updated_count = 0

    for item in parsed_rows:
        name = item['name']
        uid = item['id']
        login = item['login_type']

        target_idx = -1
        for i, acc in enumerate(existing_accounts):
            if acc['id'] == uid:
                target_idx = i
                break

        if target_idx != -1:
            existing_accounts[target_idx]['name'] = name
            existing_accounts[target_idx]['login_type'] = login
            updated_count += 1
        else:
            existing_accounts.append({'name': name, 'id': uid, 'login_type': login})
            imported_count += 1

    return imported_count, updated_count
