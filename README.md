# HLS Episode Archiver

這是一組用 Python 寫的小工具，用來做兩件事：

1. 從 xgcartoon 播放頁抓出右側所有選集名稱和網址，存成 `episodes.json`
2. 讀取 `episodes.json`，指定集數後下載 HLS 影片，最後用 FFmpeg 封裝成 `.mp4`

下載器會先抓 `.m3u8` 播放清單，再下載所有 `.ts` 分片，最後用 FFmpeg 做無損封裝。這個過程不會重新編碼，所以畫質不會被壓縮。

## 需求

- Python 3.10 或更新版本
- FFmpeg

這個專案只使用 Python 標準函式庫，不需要安裝任何 pip 套件。

下載器會自動尋找 FFmpeg：

- 專案資料夾裡的 `ffmpeg-*/bin/ffmpeg.exe`
- 或系統 `PATH` 裡的 `ffmpeg`

也可以手動指定 FFmpeg：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --ffmpeg "E:\path\to\ffmpeg.exe"
```

## 初始化

建立虛擬環境：

```powershell
python -m venv .venv
```

確認虛擬環境可以使用：

```powershell
.\.venv\Scripts\python.exe --version
```

## 產生選集清單

`Main.py` 會抓網頁右側選集，輸出成 `episodes.json`。

```powershell
.\.venv\Scripts\python.exe Main.py
```

如果要指定其他播放頁：

```powershell
.\.venv\Scripts\python.exe Main.py --url "https://www.xgcartoon.com/video/..." --output episodes.json
```

`episodes.json` 格式如下：

```json
[
  {
    "name": "第01話 究極豆腐店漂移",
    "url": "https://www.xgcartoon.com/video/.../hXszKC8gym.html"
  }
]
```

## 下載單集

集數用 `--index` 指定，從 1 開始算：

- `--index 1` 代表 `episodes.json` 第 1 筆
- `--index 2` 代表 `episodes.json` 第 2 筆
- `--index 3` 代表 `episodes.json` 第 3 筆

建議使用比較穩的下載方式：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 2 --retries 10 --request-delay 1.5 --request-jitter 1.0
```

下載完成後會放在：

```text
downloads\
```

預設會輸出成 MP4：

```text
downloads\第03話 下山專家登場_720p.mp4
```

## 常用指令

只檢查影片資訊，不下載：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --dry-run
```

指定畫質：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --quality 480p
```

輸出原始 `.ts`，不轉 MP4：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --format ts
```

輸出 MP4，但保留中間產生的 `.ts`：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --keep-ts
```

只下載前幾個分片，用來測試：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --limit-segments 3
```

## 續傳

下載中可以隨時按 `Ctrl+C` 停止。

未完成的分片會保存在類似這樣的資料夾：

```text
downloads\第03話 下山專家登場_720p.ts.parts\
```

重新執行同一個下載指令時，程式會跳過已經存在的 `.ts` 分片，只下載缺少的部分。

例如原本用這行：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 2 --retries 10 --request-delay 1.5 --request-jitter 1.0
```

中途停止後，再執行同一行即可續傳：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 2 --retries 10 --request-delay 1.5 --request-jitter 1.0
```

如果想續傳，不要刪除 `.ts.parts` 資料夾。

成功產生 MP4 後，程式會自動刪除暫存 `.ts` 和 `.ts.parts`。如果你有加 `--keep-ts`，則會保留中間的 `.ts` 檔。

## 下載卡住時怎麼辦

這個網站的 CDN 有時候不穩。如果 CLI 長時間停在同一個百分比，通常是某幾個 `.ts` 分片連線逾時。

下載器目前會自動：

- 跳過已經下載過的分片
- 重試失敗的分片
- 在不同 CDN 網域之間切換
- 對特別難抓的分片改用 HTTP Range 小區塊下載

如果還是看起來卡住，可以按 `Ctrl+C`，然後降低並行數重新執行：

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 2 --retries 12
```

並行數越低，速度越慢，但通常比較穩。

## 重要參數

```text
--index N          第幾集，從 1 開始
--quality best     畫質，可用 best、720p、480p、360p、240p
--workers N        同時下載幾個分片，預設 2
--retries N        每個分片失敗時最多重試幾次，預設 5
--request-delay S  每次 request 起跑至少間隔幾秒，預設 1.25
--request-jitter S 額外隨機等待 0 到 S 秒，預設 0.75
--format mp4       輸出格式，可用 mp4 或 ts
--dry-run          只顯示影片資訊，不下載
--keep-ts          轉成 MP4 後保留中間的 TS 檔
```

## Git 忽略項目

以下內容不會被 Git 追蹤：

- `.venv/`
- `downloads/`
- `ffmpeg-*/`
- `__pycache__/`
- 下載出來的 `.mp4`、`.ts`、暫存分片

## DownloadMissing.py

用 Python 逐集檢查並下載缺少的集數。`downloads` 裡已經完成的檔案會跳過；還沒完成的 `.parts` 資料夾仍然可以續傳。

```powershell
.\.venv\Scripts\python.exe DownloadMissing.py
```

只檢查指定範圍：

```powershell
.\.venv\Scripts\python.exe DownloadMissing.py --start 4 --end 12
```

使用比較慢、比較溫和的設定：

```powershell
.\.venv\Scripts\python.exe DownloadMissing.py --workers 1 --request-delay 2.5 --request-jitter 2.0
```
