# 移行マニュアル（別PCへの移行手順）

このアプリ（Excel転記ツール）を、別のサーバーPCへ移行するための手順です。

## 前提

- 移行先PCで **Python 3.11以上** が利用可能であること（`setup.bat` が自動でPCへインストールはしません。事前にPythonをインストールしてください）。
- 利用者登録・利用状況記録（Access DB）機能を使う場合は、移行先PCに **Microsoft Access Database Engine（64bit）** がインストールされていること。
- 管理者権限（Windowsファイアウォールの受信許可設定のみ必要）。
- ADサインインにはWindows PowerShell 5.1とADへのネットワーク接続が必要です。AD設定は [README.md](README.md) を参照してください。

## 手順1: 移行用ZIPを作成する（移行元PC）

このフォルダ直下の `create_migration_package.ps1` をPowerShellで実行します。

```powershell
cd "C:\Users\AB78698\Desktop\copilot検証\flask_app\AI活用WGアイテム\取組1_Excel転記"
.\create_migration_package.ps1
```

- 実行すると、1つ上の階層に `取組1_Excel転記_移行用_日時.zip` が作成されます。
- `.venv`（Python仮想環境）、`__pycache__`、`.pytest_cache` は自動的に除外されます（移行先PCで作り直すため）。
- `.git`（Git履歴）、`.session_secret`（セッション秘密鍵）、`.env` は除外します。移行先の鍵は初回起動時に新規作成されるため、再サインインが必要です。環境変数も移行先で設定し直してください。
- 既定では `output` フォルダ内の生成済みExcelファイルと、`data\users.accdb`（利用者DB・利用実績）も除外されます。移行元の実績データも一緒に引き継ぎたい場合は、次のようにオプションを付けて実行してください。

```powershell
.\create_migration_package.ps1 -IncludeOutputFiles -IncludeUsageData
```

出力先を変えたい場合は `-Destination "D:\移行用フォルダ"` を指定します。

テンプレート・抽出定義・AI回答・URL設定のサーバー保存DB `data\saved_items.sqlite3` も
既定ではZIPから除外します。引き継ぐ場合はアプリを停止してから `-IncludeSavedItems` を指定してください。
利用者・実績も引き継ぐ場合は `-IncludeUsageData` も指定します。移行先では同じADのIDでアクセスします。
バックアップや移行ZIPには利用者の保存内容が含まれるため、保管・配布先のアクセス権を制限してください。
以前のブラウザ保存内容は移行しません。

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

## 手順4: 同じPC内で確認する

現在のバッチは `127.0.0.1:5101` だけで待ち受けます。ブラウザも同じPCで開き、
情報システムIDとADパスワードで認証してください。ADパスワードをHTTPでLANに送ってはいけません。
TCP 5101番ポートの受信許可は不要です。

他PCからの利用は、次のIIS用の手順でHTTPSを構成してから行います。
アプリは通常、未保護のLAN HTTPアクセスを拒否します。

### 例外：一時的なHTTP検証

検証用アカウント・ダミーデータに限定して `run_http_test.bat` を使用できます。
既存のアプリをコンソールで停止してから起動し、`http://10.168.122.60:5101/` を開いてください。
通信の暗号化はありません。IIS用バッチと併用せず、確認後はCtrl+Cで停止してHTTPS構成へ戻してください。
IPアドレスが異なるPCではこのバッチは起動できません。

ファイアウォールで遮断される場合に限り、管理者が承認済みの検証PCのIPを指定して許可します。
以下の `192.0.2.10` は例示用です。実際の検証PCのIPに置き換えてください。
既存の許可ルールがある場合は重複追加しないでください。

```powershell
New-NetFirewallRule -DisplayName "Excel Transfer Temporary HTTP Test" `
    -Direction Inbound -Protocol TCP -LocalPort 5101 -LocalAddress 10.168.122.60 `
    -Profile Domain -RemoteAddress 192.0.2.10 -Action Allow
```

検証後は追加した一時ルールだけを削除します。

```powershell
Get-NetFirewallRule -DisplayName "Excel Transfer Temporary HTTP Test" -ErrorAction Stop |
    Remove-NetFirewallRule
```

## 社内LAN向けHTTPS公開（検証用の自己署名証明書）

### Excel転記ツールの旧URLを新しいトップへ転送する

旧URL `http://10.168.122.60:5101/` をIISの専用サイト `Legacy-ExcelTransfer` で受け付け、
全パスを `http://10.168.122.60/excel-transfer/` へ302転送します。
パス・クエリは引き継ぎません。古い画面のPOSTの再送や転記処理の継続は行わず、新画面で操作し直します。

1. 新URLが動作し、AppMonitorの監視ポートが15101になっていることを確認します。
2. 旧5101番のPythonプロセスを、起動元のコンソール等で停止します。新15101番のプロセスは停止しません。
3. 管理者PowerShellで `deploy\configure_legacy_redirect.ps1` を実行します。
   バックアップ後に専用プール・サイトを作成します。既存サイトは変更しません。
   ポート使用中・同名サイト等がある場合は変更せず停止します。
4. サイトの物理パスは `deploy\iis\legacy` です。専用実行ID `IIS AppPool\Legacy-ExcelTransfer` に
   当該フォルダへの読み取り権限が必要です。ソース・DBのフォルダ全体は公開しません。
   作成スクリプトは当該フォルダだけに専用プールの読み取り・実行権限を設定します。
   以前のスクリプトで作成済みの場合、500.19 / 0x80070005 はこの権限不足を示します。
   管理者PowerShellで以下を実行します（サイト作成スクリプトの再実行は不要）。

   ```powershell
   icacls.exe "C:\Users\tadsysp997\Documents\ai-app\取組1_Excel転記\deploy\iis\legacy" /grant "IIS AppPool\Legacy-ExcelTransfer:(OI)(CI)(RX)"
   ```
5. 旧URLを開いて新トップへ移動することを確認してください。`/anything?test=1` でも
   `Location: http://10.168.122.60/excel-transfer/` になることを確認します。
   旧URL用5101番はIISが使用するため、旧バッチでPythonを再起動しないでください。
6. 別PCからの転送も確認します。必要な場合のみ、管理者が承認済みの接続元に限定して
   IISの5101番への受信を許可します。転送だけでADパスワードやデータを扱う設定ではありません。

実際のIIS設定への適用は管理者実行が必要です。このスクリプトを用意しただけでは転送は有効になりません。

### 既存IISサイトの配下でHTTP検証

公開先 `http://10.168.122.60/excel-transfer/`、内部待受け `127.0.0.1:15101` の構成です。
HTTP検証用で、実アカウント・実データは使用しません。
専用HTTPSサイト用の `deploy\iis\web.config` で既存サイトの設定を上書きしないでください。

1. 管理者のPowerShellで、サイト名・バインド・物理パスを調べます。

   ```powershell
   Import-Module WebAdministration
   Get-Website | Select-Object Name, PhysicalPath, Bindings
   ```

2. `10.168.122.60` のHTTP 80番を受けている既存サイトをIISマネージャーで特定し、
   そのサイトの物理パス直下の `web.config` を安全な別フォルダへバックアップしてください。
   他サイト用やリポジトリ内の雛形ではなく、実際に使われている設定を編集します。
   `Default Web Site` が対象と確認できた場合は、管理者PowerShellで
   `deploy\configure_iis_http_test.ps1` を実行すると、IIS構成と既存のサイト直下の
   `web.config` をバックアップしてから、次項の2ルールを先頭へ追加できます。
   ARRのプロキシが無効、または同名ルールが既にある場合は変更せず停止します。
   このスクリプトを使った場合、次項の手動追加は不要です。
3. その `web.config` の `configuration/system.webServer/rewrite/rules` の
   **先頭**へ、`deploy\iis\shared-http-rules.xml` 内の2つの `rule` 要素を追加します。
   `rules` 自体は重複させません。既存の全パス向けリダイレクト・プロキシより前に配置します。
   既存の予算アプリ等のルールは変更しません。
4. サーバーのARRで `Enable proxy` が有効であることを確認します。他サイトに影響する共通設定なので、
   既に有効なら変更不要です。このHTTP構成では転送スキームヘッダーを信頼する設定は不要です。
5. サイトの `requestFiltering/requestLimits/maxAllowedContentLength` が `26214400` 以上であることを確認します。
   25MB制限はアプリでも維持します。既存サイトの設定を不用意に引き下げないでください。
6. 通常の実行アカウントで `run_iis_http_test.bat` を起動します。IIS自身はPythonを起動しません。
   WaitressがURLプレフィックスを処理し、IISは `/excel-transfer/` を保持して転送します。
   Cookie名は `excel_transfer_session`、この起動方法でのCookieパスは `/excel-transfer/` です。
7. 外部PCで `http://10.168.122.60/excel-transfer/` を開き、
   静的ファイル、サインイン、本人登録、Excel転記、利用状況、サインアウトを確認します。
   `/excel-transfer` は末尾スラッシュ付きへリダイレクトされます。
   予算アプリ等の既存URLも変わらず使えることを確認してください。
8. 確認できたら従来の5101番HTTP公開プロセスをそのコンソールで停止し、
   当該ツール用に追加した5101番の外部接続許可ルールだけを削除します。
   15101番の外部接続許可は不要です。

IISでの適用は管理者権限が必要です。権限不足で実サイトを確認できない場合、
上記の設定適用とIIS経由の実接続確認は未完了です。

公開先は `https://10.168.122.60/`、バックエンドは `http://127.0.0.1:5101/` です。
**インターネット公開用の構成ではありません。** IPアドレスが固定であることと社内ルールを確認してください。
IIS設定には管理者権限が必要です。既存サイト・他アプリのHTTPSバインドを上書きしてはいけません。
この手順は設定手順の提供であり、IISの設定や証明書の信頼を自動適用するものではありません。

### 1. 既存IIS構成を確認・バックアップする（管理者）

管理者として開いたPowerShellで実行します。

```powershell
& "$env:windir\System32\inetsrv\appcmd.exe" list site
& "$env:windir\System32\inetsrv\appcmd.exe" add backup "BeforeExcelTransferHttps"
```

IISのURL RewriteとApplication Request Routing (ARR)が必要です。
既存サイトが `10.168.122.60:443` または全IPの443番で待ち受けている場合は、
そのバインドを勝手に変更せず、管理者と専用IP・ポート・ホスト名等を再検討してください。
ARRのプロキシ有効化はサーバー共通設定なので、他サイトへの影響も管理者が確認します。

### 2. 証明書を作成する（サーバーPCの管理者）

プロジェクトのフォルダへ移動し、以下を実行します。実行ポリシーで禁止される場合は、
社内標準の承認・署名手順に従い、恒久的に実行ポリシーを緩和しないでください。

```powershell
.\deploy\create_test_certificate.ps1
```

有効期間90日のサーバー認証用証明書をローカルコンピューターの「個人」に作成します。
SANにはDNS名ではなく **IPアドレス `10.168.122.60`** を設定します。
公開証明書は `data\excel-transfer-test.cer` に出力されます。表示される拇印と有効期限を控えてください。
秘密鍵はエクスポート不可でサーバーに残します。期限切れ前に証明書の更新・再配布とIIS再バインドが必要です。

### 3. 専用のIISサイトを作成する（管理者）

1. IISマネージャーのサーバー階層で **Application Request Routing Cache → Server Proxy Settings → Enable proxy** を有効にします。既に有効なら変更不要です。
2. サーバー階層の **URL Rewrite → View Server Variables** で、`HTTP_X_FORWARDED_PROTO` と `HTTP_HOST` を許可リストへ追加します。
3. 「Webサイトの追加」で、専用サイト名（例 `ExcelTransferHttps`）と専用アプリケーションプールを指定します。
   物理パスにはプロジェクト直下ではなく **`deploy\iis` フォルダ**を指定します。
   プログラム・Access DB・セッション秘密鍵のあるフォルダをIISの物理パスにしないでください。
4. バインドは **種類 `https` / IPアドレス `10.168.122.60` / ポート `443` / ホスト名は空欄 / SNIはオフ**、
   SSL証明書は `Excel Transfer LAN Test (90 days)` を選択します。HTTPバインドは作りません。
5. アプリケーションプールは「マネージドコードなし」、サイトは匿名認証を使用します。AD本人確認はアプリが行います。
   専用プールの実行ID `IIS AppPool\ExcelTransferHttps` 等に `deploy\iis` への読み取り権限が必要です。
   プロジェクト全体への読み取りや書き込み権限は付けないでください。

`deploy\iis\web.config` がHTTPS・公開先IPを検証し、転送時に `Host` と `X-Forwarded-Proto` を固定値で上書きします。
クライアントが指定した転送ヘッダーを認証判定に使いません。エラー応答はそのままアプリから返します。
バックエンドの5101番は外部公開しないでください。

### 4. バックエンドを起動する（通常の実行アカウント）

既存のアプリをそのコンソールで停止し、**`run_iis.bat`** を実行します。
`run.bat` / `start_app.bat` と同時に起動しないでください。これらのローカル確認用バッチではIISのHTTPS判定を受け取りません。

IIS用バッチは `SESSION_HTTPS_ONLY=true` と、
`trusted_proxy=127.0.0.1` / `trusted_proxy_count=1` / `trusted_proxy_headers=x-forwarded-proto` を設定します。
Secure Cookieを使用するため、IIS経由のHTTPSで開いてください。
IIS自体はPythonプロセスを起動しません。常時運用する場合は、社内標準のサービス管理方式等で
バッチ相当の設定を持つプロセスを別途管理します。AD接続・Access DB・秘密鍵への必要な権限は実行アカウントに限定します。

### 5. 公開証明書を利用PCで信頼する

`data\excel-transfer-test.cer` **だけ**を管理された社内共有等で配布します。
受け取った証明書の拇印をサーバー側で控えた値と、別の信頼できる経路で照合してください。
利用者自身の証明書ストアへインポートする場合のPowerShell例です。
組織ポリシーで禁止される場合は管理者に依頼し、制限を迂回しないでください。

```powershell
$cer = Get-PfxCertificate -FilePath ".\excel-transfer-test.cer"
$cer | Format-List Subject, Thumbprint, NotAfter
# サーバーから確認した拇印と一致し、有効期限内であることを確認してから実行
Import-Certificate -FilePath ".\excel-transfer-test.cer" -CertStoreLocation Cert:\CurrentUser\Root
```

サーバー自身のブラウザでも同じ信頼設定が必要です。
**ブラウザの証明書警告を無視してADパスワードを入力しないでください。**
検証終了時は、配布した拇印に一致する証明書だけを各利用PCの信頼ストアから削除してください。

### 6. ファイアウォールと確認（管理者）

既存ルールとネットワークプロファイルを確認し、承認された社内接続元だけにTCP 443を許可します。
例はDomainプロファイル・同一サブネットに限定しています。他サブネットの利用者には、
管理者が承認したCIDRを指定してください。インターネット向けNATやポート転送は作成しません。

```powershell
New-NetFirewallRule -DisplayName "Excel Transfer HTTPS LAN Test" `
    -Direction Inbound -Protocol TCP -LocalPort 443 -LocalAddress 10.168.122.60 `
    -Profile Domain -RemoteAddress LocalSubnet -Action Allow
```

1. サーバーPCと利用PCで `https://10.168.122.60/` を開き、証明書警告が出ないことを確認します。
2. ブラウザの開発者ツールでCookieにSecure・HttpOnly・SameSite=Laxが付いていることを確認します。
3. ADサインイン → 必要なら本人登録 → Excel転記 → サインアウトを確認します。
4. `http://10.168.122.60:5101/` では使用できないことを確認します。443番だけを社内へ公開します。

502の場合はバックエンド停止・ポート重複、500.19の場合はモジュールと構成の権限、
500.50の場合はURL Rewriteの許可されたサーバー変数を確認してください。
HTTPSでもアプリの403になる場合は `run_iis.bat` で再起動したかとIISのヘッダー上書きを確認します。
ADサービス接続エラーはHTTPSとは別で、サーバーからADへの経路・検索範囲等を確認してください。

## 動作確認

- `テストデータ` フォルダ内のサンプル（`report_template_QJZBD-0560-H.xlsx` / `fields_config_QJZBD-0560-H.json` / `依頼書サンプル.pdf`）を使って、テンプレート選択→抽出定義選択→AI回答貼り付け→転記実行まで一通り動作することを確認してください。
- AD認証後、未登録のIDなら設定画面で本人の所属課・利用者名を登録します。既存の利用者は登録情報が引き継がれること、サインアウト後は再認証が必要なことも確認してください。

## 注意事項

- `run.bat` / `start_app.bat` は `waitress`（本番用サーバー）で常駐起動するため、`app.py` や `templates/`・`db.py` を更新した場合はプロセスを再起動しないと変更が反映されません。
- 社内LANでは本書のHTTPS・プロキシ設定と検証を完了してから利用してください。インターネット公開する場合は、さらに認証運用、アップロードファイルの検査、保存期間等を設計してください。
