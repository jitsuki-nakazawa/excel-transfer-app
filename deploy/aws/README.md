# AWSマネージド保存先

## EC2検証環境の権限付与手順

最小検証環境は、アカウント `517639017939` のリージョン `ap-northeast-1` に作成します。
現在の操作ユーザーにはEC2・IAM・SSMパラメータの参照権限が不足しているため、管理者が次を付与してから
インスタンスを作成します。

作成時の構成は次のとおりです。

- Amazon Linux 2023、`t3.micro`
- インバウンド許可ルールなし
- `Session Manager` のみで接続
- EC2インスタンスロールへ `AmazonSSMManagedInstanceCore` を付与
- 一般公開用のElastic IP、ロードバランサーは作成しない
- キーペアは緊急時の代替接続用に作成し、秘密鍵は社内承認済みの保管場所で厳重に管理する

このLinux構成はフェーズ1の最小検証向けです。認証・DB・保存機能を使わないため、
現行のWindows依存するAD認証を実装せずに検証できます。

現行のAD認証はWindows PowerShellの`System.DirectoryServices`／LDAP方式です。
Linux EC2へ移行するとこの実装はそのまま利用できないため、次のいずれかを別フェーズで検討します。
- Windows Server EC2を使い、現行のAD認証実装を維持する
- Linux対応のLDAP認証ライブラリへ置き換え、社内ADまたはAWS Managed Microsoft ADへの接続を承認する

### 1. AWS管理者が権限を付与

AWSマネージドポリシーだけを付与する場合は、操作ユーザーへ次のポリシーを一時的に関連付けます。

- `AmazonEC2ReadOnlyAccess`
- `IAMReadOnlyAccess`
- `AWSSupportAccess`

作成権限は、別途インラインポリシーまたは承認済みのCloudFormationロールで付与します。
最低限必要なのは次の操作です。

```text
ec2:DescribeVpcs
ec2:DescribeSubnets
ec2:DescribeImages
ec2:DescribeInstanceTypes
ec2:DescribeSecurityGroups
ec2:CreateSecurityGroup
ec2:RunInstances
ec2:CreateTags
ec2:DescribeInstances
iam:CreateRole
iam:AttachRolePolicy
iam:GetRole
iam:CreateInstanceProfile
iam:AddRoleToInstanceProfile
iam:PassRole
ssm:GetParameters
```

インスタンス作成権限には、使用するVPC・サブネット・AMI・インスタンスプロファイル・インスタンスロールへの
リソース制限を設定します。使用している組織ポリシーやSCPで禁止されている操作を迂回しないでください。

### 2. 権限付与後に確認

操作ユーザーで次を実行し、権限とリージョンを確認します。

```powershell
aws sts get-caller-identity --output table
aws configure get region
aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[].VpcId' --output table
aws ec2 describe-subnets --filters Name=default-for-az,Values=true --query 'Subnets[].SubnetId' --output table
aws ssm get-parameters --names /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query 'Parameters[].Value' --output text
```

表示される結果が空の場合は、デフォルトVPCまたはデフォルトサブネットが存在しないため、
管理者承認済みの専用VPC・サブネットを指定して作成します。

### MELIT OU／OpenMELIT OUでの制約

イントラネット接続環境では、利用者によるVPCの作成・編集は禁止されています。
制限のあるAWSサービス一覧No.14に従い、VPCを作成する必要がある場合は
V2が提供するService Catalog製品でTrusted VPCまたはIngress VPCを作成します。

- サブネット属性の変更は許可されません。
- ルートテーブルへのルート追加はSCPで拒否されます。
- セキュリティグループのインバウンド／アウトバウンドルールは利用者が変更できます。
- `0.0.0.0/0`へのSSH・RDP公開など不適切な設定は、V2側で自動修復される場合があります。
- 通常接続はSession Managerを優先し、SSHポート22は開放しません。

したがって、MELIT OU／OpenMELIT OUでは次を行います。

1. 利用者は既存の承認済みVPC・サブネットを使用します。
2. VPCエンドポイント、NAT Gateway、ルートテーブル、サブネットの変更は行わず、
   Session Manager接続経路はネットワーク管理者またはV2へ確認します。
3. 既存経路でSession Managerへ接続できない場合、キーペアの作成だけでは接続できません。
   インバウンドSSHを新規に許可せず、承認済みの接続方式へ切り替えます。

### Trusted VPCでのSession Manager標準構成

Amazon Linux 2023ではSSM Agentが標準導入済みで、通常は追加インストールを行いません。
利用者側で確認・設定する項目は次のとおりです。

- EC2インスタンスに、`AmazonSSMManagedInstanceCore` を付与したIAMインスタンスプロファイルを設定する
- インスタンスのセキュリティグループでアウトバウンドTCP 443を許可する
- インバウンドルールは通常不要であり、SSHポート22は開放しない

この設定は利用者の責任範囲です。

Trusted VPCであれば、ゲートウェイ型エンドポイントとインターネット出口は基盤側で提供済みです。
SSM関連のインターフェース型エンドポイントについては、設計と実装要否を利用者が判断し、
必要な場合は利用者の責任範囲で実装します。

利用者側で実装する場合は、`com.amazonaws.ap-northeast-1.ssm`、
`com.amazonaws.ap-northeast-1.ssmmessages`、`com.amazonaws.ap-northeast-1.ec2messages`
を検討します。設定後も接続できない場合は、VPC Flow Logs等の確認を含めV2サービスデスクへ問い合わせます。

Session ManagerとSSHの比較は次のとおりです。

| 項目 | Session Manager | SSH |
|---|---|---|
| 境界用FW申請 | 不要 | 必要（送信元CIDR指定） |
| インバウンドポート開放 | 不要 | 必要（22番ポート） |
| 動的IPへの対応 | 対応可 | サブネット全体の許可が必要になる場合あり |
| AWSベストプラクティス | 推奨 | 非推奨 |

Session Manager Port Forwardingを使用すると、SSH、WinSCP、DB接続などを
インバウンドポートを開放せずに運用接続できます。

### 過去に確認されたネットワーク不具合（記録）

`i-0167abaa7ff02e104` ではSession Manager接続を確認済みです。以下は接続できなかった時点の記録です。

インスタンス `i-01d5408e72406043c` は実行中で、IAMインスタンスプロファイルと
セキュリティグループのアウトバウンド443は問題ありません。ただし、関連サブネットには
SSMへの通信経路がありません。

- サブネットのルートテーブルは `10.184.112.0/24 → local` のみです。
- `0.0.0.0/0`、Transit Gateway、NAT Gatewayへのルートはありません。
- VPCにはS3・DynamoDBのゲートウェイ型エンドポイントしかなく、
  `ssm`、`ssmmessages`、`ec2messages`のインターフェイス型エンドポイントがありません。
- このサブネット名はTGWサブネット形式で、ワークロード用サブネットではない可能性があります。
- SSM Agentは起動後も上記エンドポイントへ到達できないため、Systems Managerへ未登録です。

基盤チームへの依頼は次のいずれかです。

1. TGW経由で共有サービスVPCのSSMエンドポイントへ到達可能にする
2. TGW経由の集約NAT／ファイアウォール経由でSSMの3FQDNをTCP 443で許可する
3. TGWアタッチメント専用サブネットの場合は、承認済みのワークロード用サブネットへ移行する

経路整備後はインスタンスの再起動が必要な場合があります。SSM Agentの再インストール、
SSHポート22、パブリックIP、追加のIAMポリシーは不要です。

### 基盤側で確認されたTrustedサブネットの経路

再作成済みのインスタンス `i-0167abaa7ff02e104` は、
`trusted-subnet-apne1d-Dev-JitsukiAiKensho` に配置されています。

- Trustedサブネットのルートテーブルは `0.0.0.0/0 → tgw-02679a84c6184f37d` を使用します。
- `10.0.0.0/8`、社内向けCIDR、S3／DynamoDB／S3 Expressゲートウェイエンドポイントの経路もあります。
- SSM用インターフェイスエンドポイントはVPC内にはありません。
- インスタンスのIAMロール、セキュリティグループ、NACL、ルートテーブルの基本設定には問題ありません。
- SSM未登録のため、通信経路はTGW先の出口またはファイアウォール／プロキシで止まっている可能性があります。

基盤チームへ、少なくとも次の確認を依頼します。

1. Trusted VPCアタッチメントのTGWルートテーブルに、出口VPCへ向かう `0.0.0.0/0` があるか
2. 出口VPCから `10.184.112.192/26` または `10.184.112.0/24` へ戻るルートがあるか
3. ファイアウォールまたはプロキシで次の3つのFQDNのTCP 443を許可しているか
   - `ssm.ap-northeast-1.amazonaws.com`
   - `ssmmessages.ap-northeast-1.amazonaws.com`
   - `ec2messages.ap-northeast-1.amazonaws.com`
4. DNS解決とResolverルールがこれらのFQDNを妨げていないか
5. 共有サービスVPCにSSMエンドポイントを置く構成の場合、プライベートDNSとエンドポイントSGが許可されているか

経路の切り分けにはVPC Reachability Analyzerを利用できます。対象ネットワークインターフェイスは
`eni-0f72d49da32e1d935`です。宛先はTGW出口またはインターネット出口を使用します。

経路整備後はSSM Agentが自動再試行します。登録されない場合はインスタンスを再起動し、
数分待ってSystems Manager Fleet Managerで「オンライン」になったか確認します。

停止中の旧インスタンス `i-01d5408e72406043c` はTGW用サブネットにあるため、
今後のアプリ検証はTrustedサブネット上の `i-0167abaa7ff02e104` を使用します。

### AWSマネージドコンソールでの手動作成

リージョン `ap-northeast-1`、アカウント `517639017939` を選択して、EC2コンソールの
**インスタンスを起動**を開きます。

1. 名前に `excel-transfer-poc` を設定します。
2. OSイメージで最新の **Amazon Linux 2023** を選択します。
3. インスタンスタイプで `t3.micro` を選択します。
4. キーペアは作成または既存の承認済みキーペアを選択します。
   キーペアは緊急時の代替接続用です。通常接続はSession Managerを使い、
   SSHポート22はセキュリティグループで開放しません。
5. ネットワーク設定で、承認されたVPCとサブネットを選択します。
   - デフォルトVPCが利用できる場合はデフォルトサブネットを使用します。
   - プライベートサブネットを使う場合は、`com.amazonaws.ap-northeast-1.ssm`、
     `ssmmessages`、`ec2messages` のVPCエンドポイントまたは承認済みのNAT経路が必要です。
6. パブリックIPv4の割り当ては、社内AWS標準に従います。
   Session Manager接続のみでは、インバウンドポートの開放やElastic IPは不要です。
7. セキュリティグループは作成または選択し、インバウンドルールを空にします。
   アウトバウンドルールは、EC2がSSM、PyPI、GitHub、Bedrockへ必要な通信を行える範囲だけ許可します。
8. 高度な詳細のIAMインスタンスプロファイルで、次のいずれかを設定します。
   - `AmazonSSMManagedInstanceCore` が付与された既存ロール
   - AWSマネージドポリシーを付与する新しいロール
9. 最小構成のストレージは検証用に `8 GiB` を目安とします。
10. インスタンスを作成し、インスタンス状態が実行中になってから2〜5分待ちます。

Session Managerで接続できることを確認します。

```text
EC2コンソール → インスタンス → excel-transfer-poc → 接続 → Session Manager → 接続
```

接続後、EC2側で次を確認します。

```bash
uname -a
cat /etc/os-release
python3 --version
```

接続またはSSM Agentの状態が失敗する場合は、インスタンスロール、
`AmazonSSMManagedInstanceCore`、サブネットのインターネット経路または
VPCエンドポイント、DNS設定を確認します。SSHポート22は開放しません。

## フェーズ1：EC2で最小版を実行する

Amazon Linux 2023のEC2で `minimal_app.py` を実行し、AI抽出とExcel転記を確認した手順です。
アプリはEC2の `127.0.0.1:5102` だけで待ち受けます。ポートは公開せず、ダミーデータのみを使用します。

### 初回の準備（Session Manager）

```bash
sudo dnf install -y git python3.11
sudo mkdir -p /opt/excel-transfer
sudo chown ec2-user:ec2-user /opt/excel-transfer
sudo -iu ec2-user
```

ユーザーの切り替え後に実行します。非公開リポジトリの認証を求められた場合は、アクセストークンを使用します。

```bash
git clone https://github.com/jitsuki-nakazawa/excel-transfer-app.git /opt/excel-transfer
cd /opt/excel-transfer
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements-minimal.txt
```

### Bedrockの権限

EC2のIAMロールに、次のインラインポリシーを追加します。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:ap-northeast-1:517639017939:inference-profile/jp.anthropic.claude-haiku-4-5-20251001-v1:0"
    },
    {
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": [
        "arn:aws:bedrock:ap-northeast-1::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0",
        "arn:aws:bedrock:ap-northeast-3::foundation-model/anthropic.claude-haiku-4-5-20251001-v1:0"
      ],
      "Condition": {
        "StringEquals": {
          "bedrock:InferenceProfileArn": "arn:aws:bedrock:ap-northeast-1:517639017939:inference-profile/jp.anthropic.claude-haiku-4-5-20251001-v1:0"
        }
      }
    }
  ]
}
```

### サービスとして登録

[`excel-transfer.service`](excel-transfer.service) を登録すると、EC2の起動時に自動で立ち上がり、
異常終了時は再起動します。`ec2-user` で実行します。手動起動したプロセスがある場合は先に停止します。

```bash
pkill -f "waitress --listen=127.0.0.1:5102"
sudo cp /opt/excel-transfer/deploy/aws/excel-transfer.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now excel-transfer
systemctl status excel-transfer --no-pager
curl -I http://127.0.0.1:5102/
```

ログは `sudo journalctl -u excel-transfer -n 50 --no-pager` で確認します。

コードの更新は次のとおりです。依存関係が変わった場合は、再起動の前に `pip install` も実行します。
サービス定義が変わった場合は、上の `cp` と `daemon-reload` も実行します。

```bash
cd /opt/excel-transfer
git pull
sudo systemctl restart excel-transfer
```

### ローカルPCから接続

PCに[Session Managerプラグイン](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)を入れておきます。

```powershell
aws login --profile console --region ap-northeast-1
aws ssm start-session --profile console --region ap-northeast-1 --target i-0167abaa7ff02e104 --document-name AWS-StartPortForwardingSession --parameters "portNumber=5102,localPortNumber=5102"
```

接続中に `http://127.0.0.1:5102/` を開きます。終了時は `Ctrl+C` で停止し、`aws logout --profile console` を実行します。

## GitHub Actionsによるデプロイ（フェーズ3）

`main` ブランチへの更新は、GitHub ActionsからSSM経由でEC2へ反映します。
GitHub ActionsがEC2へ直接SSH接続せず、固定のデプロイスクリプトを実行する構成です。

### AWS側で作成するもの

Megcloud-V2の承認範囲内で、管理者または利用者が次を作成します。

1. GitHub Actions用のOIDCプロバイダー
   - プロバイダーURL：`https://token.actions.githubusercontent.com`
   - 対象：`sts.amazonaws.com`
2. GitHub Actions用のIAMロール
   - 信頼ポリシーの `sub` を `main` ブランチのリポジトリに限定します。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::517639017939:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:jitsuki-nakazawa/Excel-Transfer-App:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

デプロイロールには、対象インスタンスと対象SSMドキュメントだけに限定した次の権限を付与します。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ssm:SendCommand",
      "Resource": [
        "arn:aws:ec2:ap-northeast-1:517639017939:instance/i-0167abaa7ff02e104",
        "arn:aws:ssm:ap-northeast-1::document/AWS-RunShellScript"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "ssm:GetCommandInvocation",
      "Resource": "arn:aws:ssm:ap-northeast-1:517639017939:*"
    }
  ]
}
```

組織ポリシーでOIDCプロバイダーやIAMロールの作成が禁止される場合は、このフェーズを進めず、
承認済みの管理者に作成依頼します。

### GitHub側で設定するもの

リポジトリの「Settings」→「Secrets and variables」→「Actions」で、次を設定します。

- `AWS_DEPLOY_ROLE_ARN`：作成したGitHub Actions用IAMロールのARN
- `AWS_REGION`：`ap-northeast-1`
- `EC2_INSTANCE_ID`：`i-0167abaa7ff02e104`

デプロイワークフローは、OIDCで一時的なAWS認証情報を取得し、対象EC2へSSM Run Commandを送ります。
GitHubへの長期AWSアクセスキーは保存しません。

### EC2側のリポジトリ認証

デプロイスクリプトは `git pull --ff-only origin main` を実行します。
既存のGitクローンがGitHubの認証情報を保持しているか確認します。

```bash
cd /opt/excel-transfer
git remote -v
git fetch --dry-run
```

認証に失敗する場合は、長期パスワードではなく、読み取り専用のデプロイキーまたは承認済みの
GitHub Appを使用します。秘密鍵はEC2外へコピーせず、サービスユーザーのSSHディレクトリに配置し、
リポジトリのデプロイキーとして登録します。

### デプロイ手順

1. 手動デプロイスクリプトを確認します。
2. `main` にコミットしてプッシュします。
3. GitHub Actionsの「Deploy to EC2」ジョブを確認します。
4. ジョブが成功したら、`git pull`、仮想環境更新、サービス再起動、HTTP確認まで完了しています。

## マネージド保存先の構成（後続フェーズ）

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

## 検証で得られた教訓

### EC2と接続

- Session Managerで接続できるようになったら、ポートを公開せずSSM Port ForwardingでPCへ転送します。
- EC2上のアプリは `127.0.0.1:5102` で待ち受け、ブラウザーには `http://127.0.0.1:5102/` を使用します。
- ローカルPowerShellのポート転送は接続中のみです。終了時は`Ctrl+C`で停止します。
- EC2を再起動するとポート転送は切れるため、再起動後はローカルPCから接続し直します。
- EC2を再起動してもアプリを起動し続けるにはsystemdで登録し、`Active: active (running)` とログを確認します。

```bash
sudo systemctl status excel-transfer --no-pager
curl -I --max-time 10 http://127.0.0.1:5102/
sudo journalctl -u excel-transfer -n 50 --no-pager
```

### Bedrock

- EC2のIAMインスタンスプロファイルに `bedrock:InvokeModel` を付与します。
- 推論プロファイルと基盤モデルの両方を考慮し、使用するモデルのARNを確認します。
- AI抽出では資料と抽出定義がBedrockへ送信され、利用料金が発生します。検証ではダミーデータのみ使用します。

### GitHub ActionsとOIDC

- 既存のGitHub OIDCプロバイダーがある場合は新規作成せず、既存プロバイダーを使用します。
- リポジトリ名は推測ではなく、CloudTrailの
  `AssumeRoleWithWebIdentity` イベントに記録された `sub` を基準に信頼ポリシーへ設定します。
- `aud` は通常 `sts.amazonaws.com`です。`sub` は完全一致で確認します。
- 長期AWSアクセスキーはGitHub Secretsへ保存せず、OIDCで一時認証情報を取得します。
- デプロイロールの権限は対象インスタンスと `AWS-RunShellScript` だけに限定します。
- AssumeRoleが成功した後に失敗する場合は、まずSSMコマンドの標準出力とエラー出力を確認します。

### EC2上でのGitとサービス再起動

- SSM Run Commandはrootで実行されるため、所有者が `ec2-user` の `/opt/excel-transfer` はGitの
  dubious ownershipチェックで拒否される場合があります。
- 対象リポジトリだけをGitのsystem設定へ例外として登録します。

```bash
sudo git config --system --add safe.directory /opt/excel-transfer
sudo git -C /opt/excel-transfer status
```

- デプロイスクリプトには `git pull --ff-only` を使い、fast-forward以外の変更はデプロイ側で混ぜません。
- `systemctl restart` の直後はアプリ起動前にヘルス確認が失敗する場合があるため、
  最大20秒程度待ってからHTTP確認します。
- デプロイスクリプトは、Git更新、依存関係更新、サービス定義更新、再起動、HTTP確認までを明示的に行います。
