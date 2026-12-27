# Xbox Price

日本の Xbox Store から、オリジナル Xbox と Xbox 360 の互換タイトルおよびセール情報を取得して表示する Rust 製ツールです。

**公開ページ:** https://daenomo.github.io/xbox_price/

## 実行方法

Rust stable と Cargo を使用します。

```bash
cargo run --locked
```

コンソールにはセール中のタイトルだけを表示し、割引率、価格、終了日時、Store の商品ページを掲載します。GitHub Pages 用の HTML をローカルで生成する場合は、出力先を指定します。

```bash
cargo run --locked -- --html-output site/index.html
```

## データの取得

指定された3つの日本向け SIGL リストと、Xbox の後方互換ページが公開する初代 Xbox / Xbox 360 の商品 ID を統合して重複を除き、Display Catalog API に50件ずつ照会します。後方互換リストの商品 ID とパッケージ情報から世代を分類し、日本ストアでセール中の初代 Xbox / Xbox 360 タイトルだけを表示します。

## 処理の流れ

```mermaid
sequenceDiagram
    actor User as 実行元
    participant Script as xbox-price
    participant BC as Xbox後方互換リスト
    participant SIGL as SIGL API
    participant Catalog as Display Catalog API

    User->>Script: 実行
    Script->>BC: 初代 Xbox / Xbox 360 のIDを取得
    BC-->>Script: xboxOG / xbox360 のID
    loop 3つの SIGL リスト
        Script->>SIGL: 日本向け商品IDを取得
        SIGL-->>Script: Product ID一覧
    end
    Script->>Script: IDを統合して重複を除去
    loop 50件ずつ照会
        Script->>Catalog: 日本ストアの商品詳細を要求
        Catalog-->>Script: 商品名・価格など
    end
    Script->>Script: 世代IDとパッケージ情報で分類
    alt HTML出力を指定
        Script->>Script: ListPrice < MSRP の商品を抽出してHTML生成
    else コンソール出力
        Script->>Script: ListPrice < MSRP の商品を抽出して表示
    end
```

## テストと静的チェック

```bash
cargo fmt --all -- --check
cargo test --locked
cargo clippy --locked --all-targets -- -D warnings
```

## GitHub Pages の更新

`.github/workflows/update-pages.yml` が次のタイミングで結果ページを生成し、GitHub Pages にデプロイします。

- `main` ブランチへの push
- 毎日 6:00（日本時間）ごろ
- GitHub の **Actions** タブからの手動実行

## 依存関係の更新

Dependabot が Cargo のクレートと GitHub Actions を毎日午前9時（日本時間）に確認し、更新 PR を作成します。パッチ・マイナー更新は PR のテスト成功後に squash で自動マージし、メジャー更新は手動確認にします。
