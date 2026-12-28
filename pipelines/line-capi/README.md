# pipelines/line-capi

電話番号の正規化、SHA-256化、イベント作成、Metaテストイベント送信を行います。顧客の実データやハッシュ値をこのリポジトリに保存しないでください。本番CAPIの送信接続は未実装です。

prepare_unique() はSQLiteの一意制約で同じevent_idを除外します。prepare_booking_event() は予約5項目がそろった予約だけからイベントを準備します。
