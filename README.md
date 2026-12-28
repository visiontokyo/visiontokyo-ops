# visiontokyo-ops

Meta広告、LINE・予約CAPI、計測バッチを管理する公開リポジトリ（visiontokyo/visiontokyo-ops）のひな形です。

| 場所 | 役割 |
|---|---|
| pipelines/meta-ads/ | Meta広告実績の読み取り |
| pipelines/line-capi/ | 電話番号の正規化・ハッシュ化、CAPIテスト |
| pipelines/salonboard-monitor/ | 予約項目の欠損と更新停止の監視 |
| pipelines/fp-core-sync/ | 共通データベース共有用集計値の検査 |
| pipelines/lp-pdca/ | 広告LP・YouTube下LPの集計、判定、改善案 |
| schemas/ | データ形式 |
| scripts/ | 検査とバッチ実行 |
| tests/ | 架空データによるテスト |

```bash
python3 scripts/validate.py
python3 scripts/check_sensitive.py
python3 -m unittest discover -s tests -v
python3 scripts/run_pdca.py --mode dry-run --task all
```

ドライランは架空データだけを使い、外部通信しません。test-capi は承認後の手動実行で、架空データをMetaのテストイベントへ送ります。live は、Google Sheets・Harness・fp-core・永続保存先への接続が未実装のため、有効化してもエラーで停止します。接続を追加するまでは定期実行を有効にしないでください。

詳細は [docs/secrets-and-guardrails.md](docs/secrets-and-guardrails.md) を参照してください。

このリポジトリは公開を前提にしています。秘密情報、個人情報、非公開の実績データ、内部IDをコミットしないでください。全体の流れは [docs/pdca.md](docs/pdca.md) を参照してください。
