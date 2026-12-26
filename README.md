# Xbox Price

日本の Xbox Store から、オリジナル Xbox と Xbox 360 の互換タイトルおよびセール情報を取得して表示するスクリプトです。

**公開ページ:** https://daenomo.github.io/xbox_price/

## 実行方法

Python 3.12 以上と [uv](https://docs.astral.sh/uv/) を使用します。

```bash
uv sync --frozen
uv run python xbox_price.py
```

コンソールにはセール中のタイトルだけを表示し、割引率、価格、終了日時、Store の商品ページを掲載します。GitHub Pages 用の HTML をローカルで生成する場合は、出力先を指定します。

```bash
uv run python xbox_price.py --html-output site/index.html
```

## データの取得

指定された3つの日本向け SIGL リストと、Xbox の後方互換ページが公開する初代 Xbox / Xbox 360 の商品 ID を統合して重複を除き、Display Catalog API に50件ずつ照会します。後方互換リストの商品 ID とパッケージ情報から世代を分類し、日本ストアでセール中の初代 Xbox / Xbox 360 タイトルだけを表示します。

## GitHub Pages の更新

`.github/workflows/update-pages.yml` が次のタイミングで結果ページを生成し、GitHub Pages にデプロイします。

- `main` ブランチへの push
- 毎日 6:00（日本時間）ごろ
- GitHub の **Actions** タブからの手動実行

## 依存関係の更新

Dependabot が `uv` の Python パッケージと GitHub Actions を毎週確認し、更新 PR を作成します。
