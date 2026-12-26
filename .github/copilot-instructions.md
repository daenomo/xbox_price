# Copilot Instructions

## プロジェクト概要

このリポジトリは、日本の Xbox Store のセール商品を表示する小規模なスタンドアロン Python スクリプトです。`xbox_price.py` は SIGL、Xbox 後方互換リスト、Microsoft Display Catalog を呼び出して割引中の商品情報を出力します。

1. `get_catalog_ids()` が3つの SIGL コレクション API から Product ID を取得する。
2. `get_backward_compatibility_ids()` が Xbox 後方互換ページの世代別 Product ID を取得する。
3. `get_product_details()` が統合した Product ID を Display Catalog API に渡して、日本向けの商品情報を取得する。
4. `get_platform()` が初代 Xbox と Xbox 360 の互換タイトルを分類し、`get_sale_info()` がセール状態を判定する。
5. `print_product_list()` が世代別リストと `[セール中]` または `[通常]` フラグを付けて出力する。

## ビルド、実行、テスト、静的チェック

リポジトリのルートから直接実行します。

```bash
uv run python xbox_price.py
```

GitHub Pages 用の HTML を生成する場合:

```bash
uv run python xbox_price.py --html-output site/index.html
```

`.github/workflows/update-pages.yml` は `main` への push、手動実行、毎日の定期実行で HTML を生成して Pages にデプロイします。
`.github/workflows/pull-request-checks.yml` は PR のテストと構文チェックを行い、`.github/workflows/dependabot-auto-merge.yml` は Dependabot のパッチ・マイナー更新だけをテスト成功後に squash で自動マージします。自動マージの write 権限を使うワークフローは `pull_request_target` でPRコードを checkout/実行しないでください。

実行時の依存ライブラリは `requests` です。依存関係は `pyproject.toml` と `uv.lock` で管理し、追加や更新は `uv` を使用します。

```bash
uv add requests
```

このリポジトリにはビルド設定と lint 設定はありません。標準ライブラリ `unittest` でテストします。

- 構文チェック: `uv run python -m py_compile xbox_price.py`
- テスト: `uv run python -m unittest discover -s tests`

スクリプトはライブの Microsoft API に依存するため、実行にはネットワークアクセスが必要で、上流 API の仕様変更の影響を受けます。

## アーキテクチャと主要な処理フロー

- SIGL コレクション API からゲーム ID のリストを取得する処理と、Display Catalog API から詳細を取得する処理を分離します。
- `get_backward_compatibility_ids()` は Xbox 後方互換ページの `xcat-bi-urls2.json` から `xbox360` と `xboxOG` の配列を取得します。必要な配列が見つからない場合はエラーとして扱います。
- `main()` はオーケストレーターとして扱い、各段階の処理はそれぞれの関数に残します。
- HTTP エラーは各リクエスト直後の `res.raise_for_status()` で検出します。
- SIGL、後方互換リスト、Display Catalog API の各リクエストには15秒のタイムアウトを設定します。
- `get_catalog_ids()` は `SIGL_IDS` に定義された日本向け3リストを取得・統合し、重複を除きます。`main()` は後方互換リストの `xboxOG` / `xbox360` IDを加えて重複を除きます。
- `get_product_details()` は全 Product ID を最大50件ずつ分割して Display Catalog API に照会します。
- `get_platform()` は後方互換ページから動的取得した初代 Xbox IDを優先し、世代別IDと `Xbox360BackwardCompatibil` パッケージ情報から Xbox 360 を判定します。
- セール判定は `get_sale_info()` が行います。コンソールと HTML の一覧にはセール中の商品だけを表示します。
- API のレスポンス構造を前提に、SIGL レスポンスの `id`、Display Catalog の `Products`、`LocalizedProperties`、`DisplaySkuAvailabilities` から情報を取り出します。
- セール判定は `OrderManagementData.Price.ListPrice` と `MSRP` を比較し、`ListPrice < MSRP` の商品だけを表示します。
- 商品リンクは `STORE_BASE_URL + product_id` を使用して構築します。

## コード規約

- 日本市場向けの既定値を維持します: `market="JP"`、`language="ja-jp"`、`languages="ja-jp"`。
- `get_catalog_ids(sigl_id=..., limit=None)` は単一 SIGL の指定にも対応し、既定では `SIGL_IDS` の全リストを取得します。`get_product_details(product_ids)` との関数境界を維持し、呼び出し側との依存を小さく保ちます。
- API ベース URL は文字列断片を結合して組み立ています。このパターンは自動 URL 短縮フィルター回避の意図があるため、URL 全体の変更が必要な場合を除き維持します。
- 不完全な商品データは表示できなくても処理全体を止めない方針です。`get_sale_info()` の `KeyError`、`IndexError`、`StopIteration` ガードを維持し、欠損フィールドはスキップします。
- コンソール出力は日本語です。割引率、セール価格、定価、終了日、Store URL の形式を変更する場合は、明示的な要件がある場合に限ります。
