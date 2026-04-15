#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
StockCollector - 基於 FinMind API v4 的股票資料抓取工具
使用 Tkinter 建立圖形使用者介面
"""

import os
import threading
import time
from datetime import date, timedelta

import pandas as pd
import requests
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk


# ==================== 全域常數 ====================

API_BASE_URL  = "https://api.finmindtrade.com/api/v4/data"
USER_INFO_URL = "https://api.web.finmindtrade.com/v2/user_info"

# FinMind API Bearer Token（請勿洩漏）
API_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjoic2xpbmNlYXJtIiwiZW1haWwiOiJzbGluY2Vhcm1AZ21haWwuY29tIn0.chlo2j-XVMWwizS6o7uUm8_pF7YZNlcNbov5Uslq5Bg"
)

# 基準日（end_date）：動態取得程式執行當日日期
BASE_DATE = date.today()

# 每個 CSV 檔案最多涵蓋的年份數
MAX_YEARS_PER_SEGMENT = 5


# ==================== 資料集清單定義 ====================
# 結構：{ 正體中文顯示名稱: (dataset_id, 類別, 資料頻率) }

DATASET_MAP: dict[str, tuple[str, str, str]] = {
    # ---------- 技術面 ----------
    "【技術面】台灣股價資料表":           ("TaiwanStockPrice",                         "技術面", "日"),
    "【技術面】台灣股票逐筆資料表":       ("TaiwanStockPriceTick",                     "技術面", "逐筆"),
    "【技術面】台灣股票當日沖銷資料":     ("TaiwanStockDayTrading",                    "技術面", "日"),
    "【技術面】台灣股價還原資料表":       ("TaiwanStockPriceAdj",                      "技術面", "日"),
    "【技術面】台灣股價本凈比與本益比資料表": ("TaiwanStockPER",                           "技術面", "日"),
    "【技術面】台灣股票技術指標資料":     ("TaiwanStockTechnicalIndicators",           "技術面", "日"),
    # ---------- 籌碼面 ----------
    "【籌碼面】三大法人買賣資料表":       ("TaiwanStockInstitutionalInvestorsBuySell", "籌碼面", "日"),
    "【籌碼面】信用交易資料表":           ("TaiwanStockMarginPurchaseShortSale",       "籌碼面", "日"),
    "【籌碼面】外資持股資料表":           ("TaiwanStockShareholding",                  "籌碼面", "月"),
    "【籌碼面】持股分級資料表":           ("TaiwanStockHoldingSharesPer",              "籌碼面", "週"),
    "【籌碼面】分點券商買賣資料表":       ("TaiwanStockBrokerBuySell",                 "籌碼面", "日"),
    # ---------- 基本面 ----------
    "【基本面】綜合損益表":               ("TaiwanStockFinancialStatements",           "基本面", "季"),
    "【基本面】資產負債表":               ("TaiwanStockBalanceSheet",                  "基本面", "季"),
    "【基本面】現金流量表":               ("TaiwanStockCashFlowsStatement",            "基本面", "季"),
    "【基本面】歷史股利資料表":           ("TaiwanStockDividend",                      "基本面", "年"),
    "【基本面】月營收資料表":             ("TaiwanStockMonthRevenue",                  "基本面", "月"),
    "【基本面】股東權益變動表":           ("TaiwanStockShareholdersEquity",            "基本面", "季"),
    # ---------- 其他 ----------
    "【其他】台灣股票新聞資料表":         ("TaiwanStockNews",                          "其他",   "日"),
    "【其他】減資資料表":                 ("TaiwanStockCapitalReduction",              "其他",   "日"),
    "【其他】下市資料表":                 ("TaiwanStockDelisting",                     "其他",   "日"),
    "【其他】台灣大盤資訊":               ("TaiwanMarketInfo",                         "其他",   "日"),
    "【其他】台灣加權報酬指數":           ("TaiwanStockTotalReturnIndex",              "其他",   "日"),
}

DATASET_DISPLAY_NAMES: list[str] = list(DATASET_MAP.keys())


# ==================== 工具函式 ====================


def add_years(source_date: date, years: int) -> date:
    """將指定年份數加入（或減去）日期物件，並處理閏年邊界情況。"""
    try:
        return source_date.replace(year=source_date.year + years)
    except ValueError:
        # 處理閏年二月二十九日無法對應到非閏年的邊界情況，改為二月二十八日
        return source_date.replace(year=source_date.year + years, day=28)


def split_date_ranges(
    start_date: date, end_date: date, max_years: int = MAX_YEARS_PER_SEGMENT
) -> list[tuple[date, date]]:
    """
    將日期範圍依照最大年份數分割為多個區間列表。
    回傳值為 (segment_start, segment_end) 元組的列表。
    例如：10 年範圍會被分成兩個 5 年區間。
    """
    ranges: list[tuple[date, date]] = []
    current = start_date

    while current < end_date:
        next_boundary = add_years(current, max_years)
        if next_boundary >= end_date:
            # 最後一段：延伸至 end_date
            ranges.append((current, end_date))
            break
        else:
            # 中間段：結尾為下一個邊界的前一天，避免日期重疊
            ranges.append((current, next_boundary - timedelta(days=1)))
            current = next_boundary

    return ranges


def fetch_segment(
    dataset_id: str, data_id: str, start_date: date, end_date: date
) -> pd.DataFrame:
    """
    向 FinMind API v4 發出 GET 請求，抓取單一時間區間的資料。
    若 HTTP 層級失敗或 API 回傳的 status 欄位不為 200，則拋出例外。
    """
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    params = {
        "dataset":    dataset_id,
        "data_id":    data_id,
        "start_date": start_date.strftime("%Y-%m-%d"),
        "end_date":   end_date.strftime("%Y-%m-%d"),
    }

    response = requests.get(
        API_BASE_URL, headers=headers, params=params, timeout=60
    )
    # 若 HTTP 狀態碼為 4xx / 5xx，則拋出 HTTPError
    response.raise_for_status()

    result: dict = response.json()
    api_status = result.get("status")

    if api_status != 200:
        msg = result.get("msg") or "未知錯誤"
        raise ValueError(f"API 回傳錯誤碼 {api_status}：{msg}")

    return pd.DataFrame(result.get("data") or [])


def sort_dataframe_by_date(df: pd.DataFrame) -> pd.DataFrame:
    """嘗試依據日期相關欄位將 DataFrame 由舊到新排序（升冪）。"""
    if df.empty:
        return df

    # 尋找欄名包含 "date" 的欄位（不分大小寫）
    date_col_candidates = [c for c in df.columns if "date" in c.lower()]
    if not date_col_candidates:
        return df

    primary_date_col = date_col_candidates[0]
    try:
        return df.sort_values(by=primary_date_col, ascending=True).reset_index(drop=True)
    except Exception:
        # 若排序失敗（例如混合型別），保留原始順序
        return df


def build_header_lines(
    df: pd.DataFrame,
    data_id: str,
    display_name: str,
    category: str,
    frequency: str,
    start_date: date,
    end_date: date,
) -> list[str]:
    """
    建立寫入 CSV 檔案頂部的 AI 分析標頭說明文字列表。
    每一行均以 # 符號開頭，格式符合使用者規範。
    """
    # 從顯示名稱擷取資料集短名稱，例如「台灣股價資料表」
    if "】" in display_name:
        short_name = display_name.split("】", 1)[-1].strip()
    else:
        short_name = display_name

    # 欄位說明：列出所有欄位名稱
    if df.empty:
        columns_desc = "（無資料）"
    else:
        columns_desc = "、".join(df.columns.tolist())

    return [
        f"# 數據摘要：{data_id} {category} 歷史{short_name}數據",
        f"# 總筆數：{len(df)} 筆 | 資料頻率：{frequency}資料",
        f"# 時間範圍：[開始] {start_date.strftime('%Y-%m-%d')} 至 [結束] {end_date.strftime('%Y-%m-%d')}",
        f"# 欄位說明：{columns_desc}",
        "# 排序方式：按日期由舊到新排序 (Oldest to Newest)",
    ]


def save_csv_with_header(
    df: pd.DataFrame, filepath: str, header_lines: list[str]
) -> None:
    """
    將 DataFrame 連同頂部標頭說明文字寫入 CSV 檔案。
    使用 utf-8-sig 編碼（含 BOM）以確保 Excel 能正確顯示中文字元。
    """
    with open(filepath, "w", encoding="utf-8-sig", newline="") as file_handle:
        for line in header_lines:
            file_handle.write(line + "\n")
        df.to_csv(file_handle, index=False)


def fetch_user_info() -> dict:
    """
    向 FinMind v2 API 查詢目前帳號的 API 使用次數資訊。
    回傳原始 JSON 字典；若請求失敗則回傳空字典。
    """
    try:
        response = requests.get(
            USER_INFO_URL, params={"token": API_TOKEN}, timeout=10
        )
        response.raise_for_status()
        return response.json()
    except Exception:  # pylint: disable=broad-except
        return {}


# ==================== 主視窗類別 ====================


class CollectorApp(tk.Tk):
    """StockCollector 主應用程式視窗。"""

    def __init__(self) -> None:
        super().__init__()
        self.title("StockCollector — FinMind API v4 資料抓取工具")
        self.resizable(True, False)
        self._setup_style()
        self._build_widgets()
        # 啟動後自動查詢一次 API 可用次數
        self.after(200, self._refresh_user_info)

    # ──────────────────────────────────────────
    # 介面建立
    # ──────────────────────────────────────────

    def _setup_style(self) -> None:
        """設定 ttk 元件的外觀主題樣式。"""
        style = ttk.Style(self)
        style.theme_use("clam")

    def _build_widgets(self) -> None:
        """建立並排列所有 UI 元件。"""
        root_frame = ttk.Frame(self, padding="14 14 14 14")
        root_frame.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)

        # ── 資料集 Checkbox 面板 ──
        root_frame.columnconfigure(1, weight=1)
        dataset_lf = ttk.LabelFrame(
            root_frame, text="資料集（勾選要下載的項目）", padding="6 4 6 4"
        )
        dataset_lf.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        dataset_lf.columnconfigure(0, weight=1)

        # Canvas + 捲動軸，實現可捲動的 Checkbox 清單
        cb_canvas = tk.Canvas(dataset_lf, height=210, borderwidth=0, highlightthickness=0)
        cb_scrollbar = ttk.Scrollbar(dataset_lf, orient="vertical", command=cb_canvas.yview)
        cb_canvas.configure(yscrollcommand=cb_scrollbar.set)
        cb_canvas.grid(row=0, column=0, sticky="nsew")
        cb_scrollbar.grid(row=0, column=1, sticky="ns")

        inner_frame = ttk.Frame(cb_canvas)
        canvas_win = cb_canvas.create_window((0, 0), window=inner_frame, anchor="nw")

        def _on_inner_configure(event: tk.Event) -> None:  # noqa: ANN001
            cb_canvas.configure(scrollregion=cb_canvas.bbox("all"))

        def _on_canvas_resize(event: tk.Event) -> None:  # noqa: ANN001
            cb_canvas.itemconfig(canvas_win, width=event.width)

        def _on_mousewheel(event: tk.Event) -> None:  # noqa: ANN001
            # 相容 Linux（Button-4/5）與 Windows/macOS（MouseWheel）的滾輪事件
            if event.num == 4:
                cb_canvas.yview_scroll(-1, "units")
            elif event.num == 5:
                cb_canvas.yview_scroll(1, "units")
            else:
                cb_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        inner_frame.bind("<Configure>", _on_inner_configure)
        cb_canvas.bind("<Configure>", _on_canvas_resize)
        cb_canvas.bind_all("<MouseWheel>", _on_mousewheel)
        cb_canvas.bind_all("<Button-4>", _on_mousewheel)
        cb_canvas.bind_all("<Button-5>", _on_mousewheel)

        # 依類別分組建立 Checkbox，每類別前顯示粗體分類標題，雙欄排列
        self.dataset_check_vars: dict[str, tk.BooleanVar] = {}
        categories: list[str] = ["技術面", "籌碼面", "基本面", "其他"]
        grouped: dict[str, list[str]] = {cat: [] for cat in categories}
        for name in DATASET_DISPLAY_NAMES:
            _, cat, _ = DATASET_MAP[name]
            grouped[cat].append(name)

        grid_row = 0
        for cat in categories:
            ttk.Label(
                inner_frame,
                text=f"── {cat} ──",
                font=("", 9, "bold"),
            ).grid(row=grid_row, column=0, columnspan=2, sticky="w", padx=4, pady=(6, 2))
            grid_row += 1
            items = grouped[cat]
            for i, name in enumerate(items):
                var = tk.BooleanVar(value=True)
                self.dataset_check_vars[name] = var
                ttk.Checkbutton(inner_frame, text=name, variable=var).grid(
                    row=grid_row + i // 2, column=i % 2, sticky="w", padx=8, pady=1
                )
            grid_row += (len(items) + 1) // 2

        # 全選 / 全不選 快捷按鈕列
        sel_btn_frame = ttk.Frame(dataset_lf)
        sel_btn_frame.grid(row=1, column=0, columnspan=2, sticky="e", pady=(4, 0))
        ttk.Button(
            sel_btn_frame, text="全選", width=8, command=self._select_all_datasets
        ).pack(side="left", padx=4)
        ttk.Button(
            sel_btn_frame, text="全不選", width=8, command=self._deselect_all_datasets
        ).pack(side="left", padx=4)

        # ── 股票代碼輸入欄 ──
        ttk.Label(root_frame, text="股票代碼：").grid(
            row=1, column=0, sticky="e", padx=(0, 8), pady=7
        )
        self.data_id_var = tk.StringVar()
        ttk.Entry(root_frame, textvariable=self.data_id_var, width=16).grid(
            row=1, column=1, sticky="w", pady=7
        )

        # ── 抓取年數輸入欄 ──
        ttk.Label(root_frame, text="抓取年數：").grid(
            row=2, column=0, sticky="e", padx=(0, 8), pady=7
        )
        years_frame = ttk.Frame(root_frame)
        years_frame.grid(row=2, column=1, columnspan=2, sticky="w", pady=7)
        self.years_var = tk.StringVar(value="5")
        ttk.Entry(years_frame, textvariable=self.years_var, width=7).pack(side="left")
        ttk.Label(
            years_frame,
            text=f"  年　（基準日：{BASE_DATE.strftime('%Y-%m-%d')}）",
        ).pack(side="left")

        # ── 儲存資料夾選擇 ──
        ttk.Label(root_frame, text="儲存資料夾：").grid(
            row=3, column=0, sticky="e", padx=(0, 8), pady=7
        )
        folder_frame = ttk.Frame(root_frame)
        folder_frame.grid(row=3, column=1, columnspan=2, sticky="ew", pady=7)
        self.folder_var = tk.StringVar(value=os.path.expanduser("~"))
        ttk.Entry(folder_frame, textvariable=self.folder_var, width=38).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(folder_frame, text="瀏覽…", command=self._browse_folder).pack(
            side="left", padx=(6, 0)
        )

        # ── 操作按鈕列 ──
        btn_frame = ttk.Frame(root_frame)
        btn_frame.grid(row=4, column=0, columnspan=3, pady=14)
        self.fetch_btn = ttk.Button(
            btn_frame, text="▶  開始抓取", command=self._on_fetch_clicked, width=18
        )
        self.fetch_btn.pack(side="left", padx=6)
        ttk.Button(
            btn_frame, text="清除日誌", command=self._clear_log, width=10
        ).pack(side="left", padx=6)

        # ── 執行狀態日誌區域 ──
        ttk.Label(root_frame, text="執行狀態：").grid(
            row=5, column=0, sticky="nw", padx=(0, 8), pady=(0, 2)
        )
        self.log_area = scrolledtext.ScrolledText(
            root_frame,
            height=13,
            width=66,
            state="disabled",
            wrap="word",
            font=("Courier New", 9),
        )
        self.log_area.grid(row=6, column=0, columnspan=3, pady=(2, 10))

        # ── 進度條 ──
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_bar = ttk.Progressbar(
            root_frame,
            variable=self.progress_var,
            maximum=100.0,
            mode="determinate",
        )
        self.progress_bar.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(0, 4))

        # ── 進度百分比標籤 ──
        self.progress_label_var = tk.StringVar(value="0 %")
        ttk.Label(root_frame, textvariable=self.progress_label_var).grid(
            row=8, column=0, columnspan=3, pady=(0, 2)
        )

        # ── API 可用次數資訊列 ──
        api_info_frame = ttk.Frame(root_frame)
        api_info_frame.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(4, 2))
        ttk.Label(api_info_frame, text="API 可用次數：").pack(side="left")
        self.api_usage_var = tk.StringVar(value="查詢中…")
        ttk.Label(api_info_frame, textvariable=self.api_usage_var, foreground="#1a5276").pack(
            side="left"
        )
        ttk.Button(
            api_info_frame, text="金新", width=6, command=self._refresh_user_info
        ).pack(side="right", padx=(0, 4))

    # ──────────────────────────────────────────
    # 事件處理
    # ──────────────────────────────────────────

    def _refresh_user_info(self) -> None:
        """在背景執行緒中查詢 API 可用次數，並更新標籤顯示。"""
        self.api_usage_var.set("查詢中…")

        def _query() -> None:
            info = fetch_user_info()
            if not info:
                display = "查詢失敗"
            else:
                # FinMind v2 user_info 回傳欄位參考：
                # api_request_limit_hour（每日配額）、user_count（已用）
                used  = info.get("user_count", info.get("used", "?"))
                total = info.get("api_request_limit_hour",     info.get("total", "?"))
                display = f"已用 {used} / 配額 {total} 次"
            self.after(0, lambda d=display: self.api_usage_var.set(d))

        threading.Thread(target=_query, daemon=True).start()

    def _browse_folder(self) -> None:
        """開啟資料夾選擇對話框，讓使用者選擇 CSV 檔案的儲存位置。"""
        selected = filedialog.askdirectory(title="選擇 CSV 檔案儲存資料夾")
        if selected:
            self.folder_var.set(selected)

    def _select_all_datasets(self) -> None:
        """將所有資料集的 Checkbox 設為勾選。"""
        for var in self.dataset_check_vars.values():
            var.set(True)

    def _deselect_all_datasets(self) -> None:
        """將所有資料集的 Checkbox 設為取消勾選。"""
        for var in self.dataset_check_vars.values():
            var.set(False)

    def _on_fetch_clicked(self) -> None:
        """驗證輸入欄位，並在背景執行緒中啟動資料抓取作業。"""
        # 取得所有已勾選的資料集顯示名稱列表
        selected_names = [
            name for name, var in self.dataset_check_vars.items() if var.get()
        ]
        data_id   = self.data_id_var.get().strip()
        years_str = self.years_var.get().strip()
        folder    = self.folder_var.get().strip()

        # ── 輸入驗證 ──
        if not selected_names:
            messagebox.showerror("輸入錯誤", "請至少勾選一個資料集。")
            return
        if not data_id:
            messagebox.showerror("輸入錯誤", "請輸入股票代碼（data_id）。")
            return
        if not years_str.isdigit() or int(years_str) <= 0:
            messagebox.showerror("輸入錯誤", "抓取年數必須為正整數（例如：5）。")
            return
        if not folder or not os.path.isdir(folder):
            messagebox.showerror("輸入錯誤", "請選擇有效的儲存資料夾。")
            return

        # 鎖定按鈕以防重複點擊，重置進度條與日誌
        self.fetch_btn.config(state="disabled")
        self._reset_progress()
        self._clear_log()

        # 在背景執行緒執行，避免凍結 UI
        worker_thread = threading.Thread(
            target=self._fetch_worker,
            args=(selected_names, data_id, int(years_str), folder),
            daemon=True,
        )
        worker_thread.start()

    # ──────────────────────────────────────────
    # 執行緒安全的 UI 更新輔助方法
    # ──────────────────────────────────────────

    def _log(self, message: str) -> None:
        """在日誌文字區域追加一行訊息（執行緒安全，透過 after() 排程）。"""
        def _do() -> None:
            self.log_area.config(state="normal")
            self.log_area.insert(tk.END, message + "\n")
            self.log_area.see(tk.END)
            self.log_area.config(state="disabled")

        self.after(0, _do)

    def _clear_log(self) -> None:
        """清空日誌文字區域（執行緒安全）。"""
        def _do() -> None:
            self.log_area.config(state="normal")
            self.log_area.delete("1.0", tk.END)
            self.log_area.config(state="disabled")

        self.after(0, _do)

    def _set_progress(self, value: float) -> None:
        """更新進度條數值與百分比標籤（執行緒安全）。"""
        def _do() -> None:
            self.progress_var.set(value)
            self.progress_label_var.set(f"{value:.0f} %")

        self.after(0, _do)

    def _reset_progress(self) -> None:
        """重置進度條至 0。"""
        self._set_progress(0.0)

    def _enable_fetch_btn(self) -> None:
        """重新啟用抓取按鈕（執行緒安全）。"""
        self.after(0, lambda: self.fetch_btn.config(state="normal"))

    # ──────────────────────────────────────────
    # 背景執行緒工作函式
    # ──────────────────────────────────────────

    def _fetch_worker(
        self, selected_names: list[str], data_id: str, years: int, folder: str
    ) -> None:
        """
        在背景執行緒中依序抓取所有已勾選資料集的各時間區間資料並儲存至 CSV 檔案。
        每個資料集或區間發生錯誤時，僅記錄日誌並繼續執行下一個，不中止整體作業。
        此函式不可直接操作 Tkinter 元件，一律透過 self.after() 排程 UI 更新。
        """
        try:
            end_date   = BASE_DATE
            start_date = add_years(end_date, -years)

            # 建立以股號命名的輸出子資料夾（存在時不報錯）
            output_dir = os.path.join(folder, data_id)
            os.makedirs(output_dir, exist_ok=True)

            # 預先計算總作業步驟數，用於進度條的線性更新
            date_ranges          = split_date_ranges(start_date, end_date, MAX_YEARS_PER_SEGMENT)
            total_datasets       = len(selected_names)
            segments_per_dataset = len(date_ranges)
            total_steps          = total_datasets * segments_per_dataset
            completed_steps      = 0
            all_saved_files: list[str] = []
            error_count          = 0

            self._log("▶ 開始抓取作業")
            self._log(f"  股票代碼：{data_id}")
            self._log(f"  時間範圍：{start_date}  至  {end_date}（共 {years} 年）")
            self._log(f"  資料集數：{total_datasets} 個")
            self._log(f"  儲存路徑：{output_dir}")
            self._log("─" * 58)

            for ds_idx, display_name in enumerate(selected_names):
                dataset_id, category, frequency = DATASET_MAP[display_name]
                self._log(f"\n[{ds_idx + 1}/{total_datasets}] {display_name}")
                self._log(f"  Dataset：{dataset_id}")
                ds_saved: list[str] = []

                for seg_idx, (seg_start, seg_end) in enumerate(date_ranges):
                    self._log(
                        f"  [{seg_idx + 1}/{segments_per_dataset}] "
                        f"抓取：{seg_start}  ～  {seg_end}"
                    )

                    try:
                        df = fetch_segment(dataset_id, data_id, seg_start, seg_end)
                        time.sleep(1)  # 每次請求後等待 1 秒，避免觸發 API 速率限制
                        completed_steps += 1

                        if df.empty:
                            self._log("    ⚠ 此區間無資料，跳過儲存。")
                            self._set_progress(completed_steps / total_steps * 100)
                            continue

                        # 依日期欄位由舊到新排序
                        df = sort_dataframe_by_date(df)

                        # 從顯示名稱擷取中文短名稱作為檔名前綴
                        # 例如：「【技術面】台灣股價資料表」→「台灣股價資料表」
                        if "】" in display_name:
                            file_prefix = display_name.split("】", 1)[-1].strip()
                        else:
                            file_prefix = display_name

                        # 建立輸出檔案名稱並寫入子資料夾
                        filename = (
                            f"{file_prefix}"
                            f"_{seg_start.strftime('%Y-%m-%d')}"
                            f"_{seg_end.strftime('%Y-%m-%d')}.csv"
                        )
                        filepath = os.path.join(output_dir, filename)

                        # 建立 AI 分析標頭並寫入 CSV
                        header_lines = build_header_lines(
                            df, data_id, display_name, category, frequency, seg_start, seg_end
                        )
                        save_csv_with_header(df, filepath, header_lines)
                        ds_saved.append(filename)

                        self._log(f"    ✓ 已儲存 {len(df):,} 筆  →  {filename}")

                    except ValueError as exc:
                        # API 業務邏輯錯誤（status != 200）
                        completed_steps += 1
                        error_count += 1
                        self._log(f"    ❌ [API 錯誤] {exc}　→ 略過此區間，繼續執行。")

                    except requests.Timeout:
                        completed_steps += 1
                        error_count += 1
                        self._log("    ❌ [逾時錯誤] 連線逾時　→ 略過此區間，繼續執行。")

                    except requests.HTTPError as exc:
                        completed_steps += 1
                        error_count += 1
                        self._log(f"    ❌ [HTTP 錯誤] {exc}　→ 略過此區間，繼續執行。")

                    except requests.RequestException as exc:
                        completed_steps += 1
                        error_count += 1
                        self._log(f"    ❌ [連線錯誤] {exc}　→ 略過此區間，繼續執行。")

                    except OSError as exc:
                        completed_steps += 1
                        error_count += 1
                        self._log(f"    ❌ [檔案錯誤] {exc}　→ 略過此區間，繼續執行。")

                    except Exception as exc:  # pylint: disable=broad-except
                        completed_steps += 1
                        error_count += 1
                        self._log(f"    ❌ [未知錯誤] {exc}　→ 略過此區間，繼續執行。")

                    finally:
                        self._set_progress(completed_steps / total_steps * 100)

                if ds_saved:
                    all_saved_files.extend(ds_saved)
                else:
                    self._log(f"  ⚠ {display_name} 無任何資料已儲存。")

            # ── 完成摘要 ──
            self._log("\n" + "─" * 58)
            if all_saved_files:
                self._log(f"✅ 完成！共產生 {len(all_saved_files)} 個 CSV 檔案：")
                for fname in all_saved_files:
                    self._log(f"   • {fname}")
            else:
                self._log("⚠ 作業完成，但所有資料集均無資料，未產生任何檔案。")

            if error_count:
                self._log(f"⚠ 共發生 {error_count} 個錯誤（詳見上方日誌）。")

            success_msg = (
                f"資料抓取完成！\n"
                f"共產生 {len(all_saved_files)} 個 CSV 檔案。\n"
                f"儲存位置：{output_dir}"
            )
            if error_count:
                success_msg += f"\n（共略過 {error_count} 個錯誤區間）"

            self.after(
                0, lambda m=success_msg: messagebox.showinfo("抓取完成", m)
            )
            # 抓取完成後自動刷新 API 可用次數
            self.after(0, self._refresh_user_info)

        except OSError as exc:
            # 建立輸出資料夾失敗（例如磁碟空間不足或權限不足）
            error_msg = f"無法建立輸出資料夾：{exc}"
            self._log(f"❌ [資料夾錯誤] {error_msg}")
            self.after(
                0, lambda m=error_msg: messagebox.showerror("資料夾錯誤", m)
            )

        except Exception as exc:  # pylint: disable=broad-except
            error_msg = f"未預期的錯誤：{exc}"
            self._log(f"❌ [錯誤] {error_msg}")
            self.after(
                0, lambda m=error_msg: messagebox.showerror("錯誤", m)
            )

        finally:
            # 無論成功或失敗，都重新啟用抓取按鈕
            self._enable_fetch_btn()


# ==================== 程式進入點 ====================

if __name__ == "__main__":
    app = CollectorApp()
    app.mainloop()
