# AWSマネージド保存先

Windows／AD向けの既存機能を維持し、利用者・実績・保存情報をRDS PostgreSQLへ、保存Excelテンプレート本体をS3へ移します。AWSリソースの作成や配信方式はここでは定義せず、社内AWSの既存標準に合わせてください。

## 移行対象

- 所属課・利用者登録・転記実績：AccessからPostgreSQLへ
- 抽出定義・AI回答・設定：ローカルSQLiteからPostgreSQLへ
- Excelテンプレート本体：ローカルSQLiteからS3へ
- 画面が利用する保存APIの形式は維持します。
- 生成したExcelは既存どおりダウンロード応答として返し、S3には保存しません。
- AD認証は現行のWindows PowerShell実装を維持します。ホストからADへの社内ネットワーク経路が必要です。
- AWS用の依存一覧は `requirements-aws.txt` です。RDS／S3モードではAccess ODBCやpywin32を必要としません。

`users.accdb` と `saved_items.sqlite3` の既存データは自動移行しません。PoCではダミーアカウントとサンプルファイルを使用してください。実データ移行が必要な場合は、別途承認済みのエクスポート・移行手順を用意します。

## AWS側の前提

- 承認済みのプライベートRDS for PostgreSQLとプライベートS3バケット
- アプリ実行環境からRDSとADへの必要最小限の通信経路
- S3のアクセスにはインスタンスロール等、社内標準のIAM認証を使用し、固定アクセスキーを設定しない
- S3 Block Public Access、暗号化、保持設定は社内標準を適用
- DB接続文字列は承認済みのシークレット管理・プロセス起動方式でアプリへ渡す。ソース、User Data、ログ、コマンド履歴へ記録しない
- 既定のPostgreSQL TLS検証モード `verify-full` で使う場合、RDS CAバンドルをホストに配置

アプリ用DBロールには、`departments`、`users`、`usage_log`、`saved_items`、`saved_item_object_cleanup` へのSELECT／INSERT／UPDATE／DELETEと、IDENTITYシーケンスのUSAGE権限が必要です。テーブル作成はアプリ実行時に行わず、別の管理者権限で実施します。

アプリ用IAMロールには、設定したテンプレート用prefix内の `s3:GetObject`、`s3:PutObject`、`s3:DeleteObject` を付与します。バージョニングを有効にする場合は、保存したバージョンIDを削除する `s3:DeleteObjectVersion` も必要です。アプリは `s3:ListBucket` を使用しません。SSE-KMSのカスタマー管理キーを使う場合は、KMSキー側でもアプリ用ロールに必要な暗号化・復号権限を設定します。

## アプリ設定

社内標準のプロセス／サービス設定で次の環境変数を指定します。

| 変数 | 必須 | 用途 |
|---|---:|---|
| `EXCEL_TRANSFER_STORAGE_MODE` | はい | `aws` を指定してマネージド保存先を有効化 |
| `EXCEL_TRANSFER_DATABASE_URL` | はい | PostgreSQL接続文字列。承認済みのシークレット管理から設定 |
| `EXCEL_TRANSFER_DATABASE_SSLMODE` | いいえ | 既定値 `verify-full`。セキュリティ承認なく弱めない |
| `EXCEL_TRANSFER_DATABASE_SSLROOTCERT` | 必要な場合 | RDS CAバンドルのパス |
| `EXCEL_TRANSFER_S3_BUCKET` | はい | 保存Excelテンプレート用の非公開バケット |
| `EXCEL_TRANSFER_S3_PREFIX` | いいえ | オブジェクトprefix。既定値 `excel-transfer/templates` |
| `EXCEL_TRANSFER_AWS_REGION` | いいえ | S3のリージョン。未指定時はホスト／プラットフォーム設定を使用 |
| `SESSION_SECRET` | ホスト運用では必須 | 承認済みシークレット管理から渡す安定したランダム値 |
| `SESSION_HTTPS_ONLY` | ホスト運用では必須 | HTTPS経由のアクセス時は `true` |

`EXCEL_TRANSFER_STORAGE_MODE=aws`、`EXCEL_TRANSFER_DATABASE_URL`、`EXCEL_TRANSFER_S3_BUCKET` をすべて設定します。`aws` モードで接続先が不足している場合や、`local` モードのままAWS接続情報だけ設定した場合は、起動・保存処理でエラーにしてローカルへ黙って切り替わらないようにします。`local` モード（既定）では従来のローカルAccess／SQLiteを使います。

## DB初期化

アプリ起動前に、DB管理者が空のPoC DBへ [`postgres-schema.sql`](postgres-schema.sql) を社内承認済みのマイグレーションツールで適用してください。適用後、アプリ用DBロールへ上記の必要権限だけを付与します。このSQLは所属課マスタと空のテーブルを作成し、既存利用者・実績データは移行しません。

既存の本番DBへレビューなしで適用しないでください。初期スキーマ適用後の変更も、アプリ展開前に別途レビュー済みのマイグレーションとして適用してください。

## 機能確認

ダミーADアカウントとサンプルExcelを使って、次を確認します。

1. サインイン、初回利用者登録、登録情報更新、サインアウト
2. PostgreSQL上での所属課・利用実績の保持と利用状況表示
3. 抽出定義・AI回答・設定の保存、一覧、名前変更、上書き、削除
4. S3へのテンプレート保存・読込・上書き・削除。S3削除に失敗した場合、DBに再試行用の記録が残る
5. `.xlsx` と `.xlsm` のサンプルで転記し、生成ファイルをダウンロード
6. アプリ再起動後も、利用者・実績・保存情報が利用できる

S3削除待ちの記録は、その後の保存API操作で再試行します。運用者は同じDB・バケット・リージョン・IAMロール設定で `python user_storage.py` を実行して再試行することもできます。
