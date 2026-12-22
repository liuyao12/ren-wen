# 分開發布閱讀器與履歷資料

在 Ren-Wen 的 Pages 工作流程選定發布範圍。來源為 CBR 已推送的提交。公開網站仍使用原本的 GitHub Pages 網址。使用介面或履歷發布時請填完整的 CBR 提交編號。

| scope | 更新範圍 | 檢查 |
| --- | --- | --- |
| ui | `ui_files` 逐一指定的根目錄 HTML、assets 下的 JS 或 CSS，路徑間以空格分隔 | 確認資料及未指定檔案不變，檢查 JS 與瀏覽器 |
| luli | 只有 `data/qing-luli.json` | 用來源提交的履歷測試核對線上介面與新索引，驗證公開欄位及查詢 |
| full | CBR 整站，含文獻庫、其餘資料及閱讀器 | 保留全庫驗證與測試，完成後才進入發布佇列 |

例如只更新履歷查詢介面，先將 `CBR_SHA` 設為本次已核對的提交，再執行下列命令。若同時變更了相依模組，請在 `ui_files` 列出全部相關檔案。

```sh
gh workflow run pages.yml -R liuyao12/ren-wen --ref main -f scope=ui -f source_ref="$CBR_SHA" -f 'ui_files=luli.html assets/luli-reader.js assets/luli.js assets/luli.css'
```

單獨更新履歷索引時使用下列命令。

```sh
gh workflow run pages.yml -R liuyao12/ren-wen --ref main -f scope=luli -f source_ref="$CBR_SHA"
```

可加 `-f verify_only=true` 測試組裝結果，這次執行不會部署。介面與資料格式若一起演進，先發布相容於既有資料的介面，再發布新資料。不要把未核對的姓名合併判斷、書影或本機路徑寫入公開索引。

每種發布各自排隊。寫入網站前共用一個發布佇列，讀取當時的 `deployment.json`，以 `baseCommit` 重建已驗證的文獻庫，依 `componentSources` 套用另行發布的檔案，最後才更新本次指定的檔案。舊清單的 `commit` 是第一次重建的基底。新版 `commit` 表示本次來源，`scope` 記更新範圍。各檔案有雜湊，`corpusHash` 另涵蓋履歷索引以外的全部資料。發布後再次核對清單、檔案與瀏覽器實際結果。

整站提交收錄相同內容時，自動移除相應的單檔版本。若整站提交與單獨發布的版本都修改了同一檔案且內容不同，先在 CBR 校合該檔，按上述方式發布校合後的單檔，再重跑整站發布。不要以舊成品覆蓋已另行發布的檔案。
