# Tapo P110M Cycle Tester（繁體中文）

這是一個基於瀏覽器介面的 TP-Link Tapo P110M 硬體循環測試工具。

## 功能特色

- 可調整流程時間：power on -> countdown -> power off -> wait -> power on
- 支援兩種模式：`local` 與 `remote`
- 可設定循環次數與每段時間
- 發生 exception 時自動停止
- 每輪提供 `off_count` 驗證的事件 log
- 啟動前 Pre-check Gate（連續探測插座狀態）
- 每輪提供 `off_latency_ms` / `on_latency_ms` 延遲指標
- 支援 `PASS_WITH_RETRY` 分級（回報重試但通過的輪次）
- 測試完成自動輸出 Summary CSV
- 帳號密碼改由 `config/tapo_credentials.txt` 讀取（GUI 不顯示密碼）
- GUI 顯示階段倒數與進度條
- 支援一鍵匯出最新報告（`/api/report/latest`）
- 提供瀏覽器 Dashboard 進行控制與監看

## 預設測試流程

- `cycle_count`: 5
- `on_duration_s`: 180
- `off_duration_s`: 20

## 安裝與啟動

1. 建立或啟用 Python environment。
2. 安裝相依套件：
   - `pip install -r requirements.txt`
3. 建立帳密檔：
   - 複製 `config/tapo_credentials.txt.example` 為 `config/tapo_credentials.txt`
   - 編輯內容：
     - `email=你的Tapo帳號`
     - `password=你的Tapo密碼`
4. 啟動應用程式：
   - `python -m uvicorn app.main:app --host 0.0.0.0 --port 8711 --reload`
5. 開啟瀏覽器：
   - `http://127.0.0.1:8711`

## 安全建議

- `runtime_state.json` 會保存當次設定（含帳密），請避免外傳。
- 測試完成後建議定期輪替 Tapo 帳號密碼。

## 模式行為

- `remote`：僅由本程式控制 Tapo 插座。
- `local`：與 `remote` 相同，並可在斷電前額外執行 `local_shutdown_cmd`。

## Log 格式

Log 儲存於 `logs/<run_id>.jsonl`。

每行包含以下欄位：

- `ts`
- `run_id`
- `cycle`
- `phase`
- `event`
- `off_count`
- `result`
- `detail`

## Summary 報告

- 檔案位置：`logs/<run_id>_summary.csv`
- 主要欄位：`cycle`, `result`, `retry_extra_count`, `off_latency_ms`, `on_latency_ms`, `cycle_duration_s`
- 下載 API：`GET /api/report/latest`

## 通過條件

- 所有循環完成且沒有 `run_fail`
- 每輪都包含 `turn_off_confirmed`
- 每次斷電時 `off_count` 必須等於該輪 cycle index
