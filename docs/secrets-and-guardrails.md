# 秘密情報と安全ルール

## 基本ルール

- mainへの変更は、オーナーが対象コミットを承認したPRのマージだけにします。
- 秘密情報はGitHub EnvironmentのSecretsに保存し、ファイル、ログ、PR、成果物に書きません。
- お客様の氏名、電話番号、メール、LINE表示名、予約明細、個人を識別できるハッシュ値をGitHubや共有Sheetsへ保存しません。
- PRのCIには本番の秘密情報を渡しません。pull_request_target は使いません。
- 広告予算、配信設定、既存Worker、共有権限はこのリポジトリの初期処理では変更しません。
- 自動検査では氏名を完全には検出できないため、push前に差分を目視します。
- 漏えい時は担当と秘書へ知らせ、無効化・再発行を優先します。履歴の書き換えはオーナーの承認後です。

## 初回投入前に確認・設定する項目

### GitHub Secrets

| 名前 | 環境 | 用途 | 名称の根拠 |
|---|---|---|---|
| META_ADS_TOKEN | automation | Meta広告の読み取り | 既存の環境変数名 |
| META_LINE_CAPI_TEST_TOKEN | capi-test | Metaテストイベント送信 | 既存の環境変数名 |
| VT_LINE_CAPI_TEST_EVENT_CODE | capi-test | Metaテストイベントコード | 既存Harnessの設定名 |
| META_CAPI_TOKEN | automation | 本番CAPI | 今回提案する名前。未設定 |
| GOOGLE_SERVICE_ACCOUNT_JSON | automation | 対象Sheetsに限定したGoogle接続 | 今回提案する名前。未設定 |
| LINE_HARNESS_MONITOR_KEY | automation | Harnessの監視用認証 | 今回提案する名前。既存APIが専用の読み取り権限に対応するか要確認 |
| FP_CORE_PROJECT_KEY | automation | 指定プロジェクト専用の受け口 | 今回提案する名前。受け口自体が未確認 |
| OWNER_AI_ALERT_WEBHOOK_URL | automation | 承認済み「承認済み通知AI」経由の通知 | 今回提案する名前。中継先は未確認 |

既存のHarness用設定名には VT_LINE_CAPI_SECRET、LINE_SHARED_SECRET もあります。これらは既存Worker側の設定であり、初期状態ではGitHubへ複製しません。

### GitHub Variables

| 名前 | 初期値・内容 |
|---|---|
| ENABLE_SCHEDULED_PDCA | 未設定またはfalse。定期実行を許可するときtrue |
| SCHEDULED_PDCA_MODE | dry-run または live。未設定時はdry-run |
| ENABLE_CAPI_TEST | 未設定またはfalse |
| ENABLE_LIVE_PDCA | 未設定またはfalse |
| ENABLE_EXTERNAL_ALERTS | 未設定またはfalse |
| META_GRAPH_API_VERSION | 使用するMeta Graph APIのバージョン。有効化前に確認 |

### 環境

- capi-test：main限定。@visiontokyo の承認を必須にします。
- automation：main限定。毎朝の自動実行を止めないため、初回承認後は日々の承認を求めない構成にできます。代わりに、接続と有効化をオーナーが事前承認します。
- 両方の環境を、Secrets登録より先に作成してください。
- GitHubのリポジトリで利用できる保護機能は、契約プランを確認してください。

## 定期実行

| JST | 処理 |
|---|---|
| 毎日08:10 | 前日分のデータ蓄積、CAPI、予約監視、fp-core連携 |
| 毎日12:00、16:00 | SALON BOARDの欠損・更新停止監視 |

GitHub Actionsの定期実行は遅れる場合があります。定期ワークフローは既定ブランチに置かれた後に有効になります。

## 有効化の順序

1. ローカルとCIで検査・テスト・ドライランを通します。
2. 各データ接続を追加し、永続保存先と重複防止を確認します。
3. 架空データでCAPIテストを行います。
4. オーナーの承認後、対象を限定してliveを有効にします。
5. 既存のbox定期処理と二重に書き込まないよう、処理ごとの実行元を1つに決めます。
6. 外部通知は別途承認後に有効にします。Discordへの通知は必ず「承認済み通知AI」経由です。

## 接続先IDと追加の監視設定
以下はGitHub Secretsに保存します。未設定の場合、外部接続は行いません。

| 名前 | 用途 |
|---|---|
| META_AD_ACCOUNT_ID | Meta広告アカウント |
| META_PIXEL_ID | Meta Pixel。capi-test と automation の両方に設定 |
| GOOGLE_LP_SPREADSHEET_ID | LP計測シート |
| GOOGLE_DRIVE_FOLDER_ID | 非公開資料の保存先 |
| LINE_HARNESS_BASE_URL | 公式LINE連携の接続先 |
| SALONBOARD_MONITOR_URL | 予約監視の接続先 |
| FP_CORE_PROJECT_CODE | 共通データベースの対象プロジェクト |
| FP_CORE_ENDPOINT | 共通データベースの接続先 |
| PUBLIC_SCAN_DENYLIST | 追加で検出したい値。改行区切り。ローカルまたは信頼できる検査環境で使用 |

公開リポジトリのActionsログと成果物は誰でも読める可能性があります。実データの集計値も公開ログへ出力しません。
