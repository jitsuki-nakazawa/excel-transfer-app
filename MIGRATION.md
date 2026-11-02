# 移行マニュアル（別PCへの移行手順）

このアプリ（Excel転記ツール）を、別のサーバーPCへ移行するための手順です。

## 前提

- 移行先PCで **Python 3.11以上** が利用可能であること（`setup.bat` が自動でPCへインストールはしません。事前にPythonをインストールしてください）。
- 利用者登録・利用状況記録（Access DB）機能を使う場合は、移行先PCに **Microsoft Access Database Engine（64bit）** がインストールされていること。
- 管理者権限（Windowsファイアウォールの受信許可設定のみ必要）。

## 手順1: 移行用ZIPを作成する（移行元PC）

このフォルダ直下の `create_migration_package.ps1` をPowerShellで実行します。

```powershell
cd "C:\Users\AB78698\Desktop\copilot検証\flask_app\AI活用WGアイテム\取組1_Excel転記"
.\create_migration_package.ps1
```

- 実行すると、1つ上の階層に `取組1_Excel転記_移行用_日時.zip` が作成されます。
- `.venv`（Python仮想環境）、`__pycache__`、`.pytest_cache` は自動的に除外されます（移行先PCで作り直すため）。
- 既定では `output` フォルダ内の生成済みExcelファイルと、`data\users.accdb`（利用者DB・利用実績）も除外されます。移行元の実績データも一緒に引き継ぎたい場合は、次のようにオプションを付けて実行してください。

```powershell
.\create_migration_package.ps1 -IncludeOutputFiles -IncludeUsageData
```

出力先を変えたい場合は `-Destination "D:\移行用フォルダ"` を指定します。

## 手順2: ZIPを移行先PCへコピーする

作成されたZIPファイルを、USBメモリや社内共有フォルダ経由で移行先PCへコピーします。

## 手順3: 移行先PCで展開しセットアップする

1. ZIPを任意のフォルダへ展開します（例: `C:\ExcelTenkiTool\`）。
2. 展開したフォルダ内の `setup.bat` をダブルクリックで実行します。
   - Python環境（`.venv`）が新規作成され、`requirements.txt` の依存パッケージがインストールされます。
   - 「Setup completed.」と表示されれば成功です。
3. `start_app.bat` をダブルクリックで実行します。
   - 初回のみセットアップが走っていない場合は自動で `setup.bat` を実行します。
   - アプリが起動し、既定のブラウザで `http://127.0.0.1:5101/` が自動的に開きます。

## 手順4: 他のPCから利用できるようにする（社内公開する場合）

1. 移行先PC（サーバー役）で、TCP 5101番ポートの受信をファイアウォールで許可します（管理者権限が必要です）。

   ```powershell
   New-NetFirewallRule -DisplayName "Excel転記ツール 5101" -Direction Inbound -Protocol TCP -LocalPort 5101 -Action Allow
   ```

2. 以後は `run.bat`（`waitress` で常駐起動、ブラウザは開かない）でアプリを起動しておきます。
3. 利用者PCから、`ipconfig` 等で確認したサーバーPCのIPv4アドレスを使い、`http://サーバーPCのIPアドレス:5101` へブラウザでアクセスします。

## 動作確認

- `テストデータ` フォルダ内のサンプル（`report_template_QJZBD-0560-H.xlsx` / `fields_config_QJZBD-0560-H.json` / `依頼書サンプル.pdf`）を使って、テンプレート選択→抽出定義選択→AI回答貼り付け→転記実行まで一通り動作することを確認してください。
- 利用者登録機能を使う場合は、画面右上の「⚙️ 設定」から利用者登録を行い、`data\users.accdb` が自動作成されることを確認してください。

## 注意事項

- `run.bat` / `start_app.bat` は `waitress`（本番用サーバー）で常駐起動するため、`app.py` や `templates/`・`db.py` を更新した場合はプロセスを再起動しないと変更が反映されません。
- これは社内検証用の構成です。外部公開する場合は、認証、CSRF対策、アップロードファイルの検査、HTTPS、保存期間の設計を追加してください。
