import argparse
import json
import re
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json"
}

SIGLS_API_URL = "https://" + "catalog.gamepass.com" + "/sigls/v2"
CATALOG_API_URL = "https://" + "displaycatalog.mp.microsoft.com" + "/v7.0/products"
STORE_BASE_URL = "https://" + "www.xbox.com" + "/ja-jp/games/store/p/"
BACKWARD_COMPATIBILITY_IDS_URL = (
    "https://" + "www.xbox.com"
    + "/en-US/games/backward-compatibility/js/xcat-bi-urls2.json"
)
SIGL_IDS = (
    "95f39cf3-48ec-4d3c-83e6-a7f6916fbdfe",
    "f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e",
    "29a81209-df6f-41fd-a528-2ae6b91f719c",
)

# 1. 複数のコレクションAPIから商品IDリストを取得する
def get_catalog_ids(sigl_id=None, limit=None):
    sigl_ids = (sigl_id,) if sigl_id is not None else SIGL_IDS
    ids = []
    for current_sigl_id in sigl_ids:
        params = {
            "id": current_sigl_id,
            "language": "ja",
            "market": "jp"
        }
        res = requests.get(SIGLS_API_URL, params=params, headers=HEADERS, timeout=15)
        res.raise_for_status()
        data = res.json()

        # 先頭要素はメタデータなので除外し、idを持つ要素だけ抽出
        ids.extend(item["id"] for item in data if "id" in item)

    ids = list(dict.fromkeys(product_id.upper() for product_id in ids))
    return ids if limit is None else ids[:limit]


def get_backward_compatibility_ids():
    res = requests.get(
        BACKWARD_COMPATIBILITY_IDS_URL,
        headers=HEADERS,
        timeout=15,
    )
    res.raise_for_status()

    ids_by_generation = {}
    for generation in ("xbox360", "xboxOG"):
        match = re.search(
            rf'gameIdArrays\["{generation}"\]\s*=\s*(\[[^\]]*\])\s*;',
            res.text,
        )
        if match is None:
            raise ValueError(
                f"Xbox backward-compatibility ID list not found: {generation}"
            )

        product_ids = json.loads(match.group(1))
        if not isinstance(product_ids, list) or not all(
            isinstance(product_id, str) for product_id in product_ids
        ):
            raise ValueError(
                f"Invalid Xbox backward-compatibility ID list: {generation}"
            )
        ids_by_generation[generation] = list(
            dict.fromkeys(product_id.upper() for product_id in product_ids)
        )

    return ids_by_generation


# 2. カタログAPIから価格やタイトルなどの詳細を取得する
def get_product_details(product_ids, batch_size=50):
    if not product_ids:
        return []

    products = []
    for start in range(0, len(product_ids), batch_size):
        batch = product_ids[start:start + batch_size]
        params = {
            "bigIds": ",".join(batch),
            "market": "JP",
            "languages": "ja-jp",
            "MS-CV": "DGU1mcuYo0WMMp+F.1"
        }
        res = requests.get(CATALOG_API_URL, params=params, headers=HEADERS, timeout=15)
        res.raise_for_status()
        products.extend(res.json().get("Products", []))
    return products


# 3. 初代 Xbox と Xbox 360 の互換タイトルを分類し、セール状態を付けて表示
def get_platform(product, original_xbox_ids, xbox360_ids=()):
    properties = product.get("Properties", {})
    package_family = properties.get("PackageFamilyName", "")
    product_id = product["ProductId"].upper()

    if product_id in original_xbox_ids:
        return "オリジナル Xbox"
    if (
        product_id in xbox360_ids
        or "Xbox360BackwardCompatibil" in package_family
    ):
        return "Xbox 360"
    return None


def get_sale_info(product):
    try:
        availabilities = product["DisplaySkuAvailabilities"][0]["Availabilities"]
        purchase_info = next(
            a for a in availabilities if "Purchase" in a.get("Actions", [])
        )
        price_data = purchase_info["OrderManagementData"]["Price"]
        list_price = price_data["ListPrice"]
        msrp = price_data["MSRP"]
        end_date = purchase_info["Conditions"].get("EndDate", "不明")

        if list_price < msrp:
            return {
                "on_sale": True,
                "discount": round((1 - list_price / msrp) * 100),
                "list_price": list_price,
                "msrp": msrp,
                "end_date": end_date,
            }
    except (KeyError, IndexError, StopIteration):
        pass

    return {"on_sale": False}


def print_product_list(label, products):
    sale_products = [
        (product, sale)
        for product in products
        if (sale := get_sale_info(product))["on_sale"]
    ]
    print(f"\n## {label} セール中（{len(sale_products)}件）")
    if not sale_products:
        print("該当なし")
        return

    for product, sale in sale_products:
        title = product["LocalizedProperties"][0]["ProductTitle"]
        product_id = product["ProductId"]
        print(f"[セール中] 【{sale['discount']}% OFF】{title}")
        print(
            f"  価格: ¥{int(sale['list_price']):,} "
            f"(定価: ¥{int(sale['msrp']):,})"
        )
        print(f"  終了: {sale['end_date']}")
        print(f"  URL : {STORE_BASE_URL}{product_id}")


def render_html(classified, product_count):
    updated_at = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M JST")
    sections = []

    for label, products in classified.items():
        rows = []
        sale_products = [
            (product, sale)
            for product in products
            if (sale := get_sale_info(product))["on_sale"]
        ]
        for product, sale in sale_products:
            title = escape(product["LocalizedProperties"][0]["ProductTitle"])
            product_id = escape(product["ProductId"], quote=True)
            url = f"{STORE_BASE_URL}{product_id}"
            status = f"セール中 ({sale['discount']}% OFF)"
            price = (
                f"¥{int(sale['list_price']):,} "
                f"(定価: ¥{int(sale['msrp']):,})"
            )
            end_date = escape(sale["end_date"])
            sort_end_date = escape(sale["end_date"], quote=True)

            rows.append(
                "<tr>"
                f'<td data-sort-type="number" data-sort-value="{sale["discount"]}">{status}</td>'
                f'<td><a href="{url}">{title}</a></td>'
                f'<td data-sort-type="number" data-sort-value="{sale["list_price"]}">{price}</td>'
                f'<td data-sort-value="{sort_end_date}">{end_date}</td>'
                "</tr>"
            )

        if rows:
            table_body = "\n".join(rows)
        else:
            table_body = '<tr><td colspan="4">該当タイトルなし</td></tr>'
        sections.append(
            f"<section><h2>{escape(label)} セール中 ({len(sale_products)}件)</h2>"
            "<table><thead><tr>"
            '<th scope="col" aria-sort="none"><button type="button" class="sort-button">状態<span class="sort-indicator" aria-hidden="true"></span></button></th>'
            '<th scope="col" aria-sort="none"><button type="button" class="sort-button">タイトル<span class="sort-indicator" aria-hidden="true"></span></button></th>'
            '<th scope="col" aria-sort="none"><button type="button" class="sort-button">価格<span class="sort-indicator" aria-hidden="true"></span></button></th>'
            '<th scope="col" aria-sort="none"><button type="button" class="sort-button">セール終了<span class="sort-indicator" aria-hidden="true"></span></button></th>'
            "</tr></thead>"
            f"<tbody>{table_body}</tbody></table></section>"
        )

    sort_script = """
<script>
(() => {
  const collator = new Intl.Collator("ja", { numeric: true, sensitivity: "base" });

  document.querySelectorAll("table").forEach((table) => {
    const headers = Array.from(table.tHead.rows[0].cells);
    const body = table.tBodies[0];

    headers.forEach((header, columnIndex) => {
      const button = header.querySelector(".sort-button");
      button.addEventListener("click", () => {
        const direction =
          header.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
        const multiplier = direction === "ascending" ? 1 : -1;

        headers.forEach((item) => {
          item.setAttribute("aria-sort", "none");
          item.querySelector(".sort-indicator").textContent = "";
        });
        header.setAttribute("aria-sort", direction);
        button.querySelector(".sort-indicator").textContent =
          direction === "ascending" ? "▲" : "▼";

        const rows = Array.from(body.rows)
          .map((row, index) => ({ row, index }))
          .filter(({ row }) => row.cells.length === headers.length);

        rows.sort((left, right) => {
          const leftCell = left.row.cells[columnIndex];
          const rightCell = right.row.cells[columnIndex];
          const leftValue = leftCell.dataset.sortValue ?? leftCell.textContent.trim();
          const rightValue = rightCell.dataset.sortValue ?? rightCell.textContent.trim();
          const comparison = leftCell.dataset.sortType === "number"
            ? Number(leftValue) - Number(rightValue)
            : collator.compare(leftValue, rightValue);

          return comparison * multiplier || left.index - right.index;
        });

        rows.forEach(({ row }) => body.append(row));
      });
    });
  });
})();
</script>
"""

    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Xbox 互換タイトルのセール情報</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1100px; padding: 0 1rem; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border: 1px solid #ccc; padding: .5rem; text-align: left; }}
    th {{ background: #f2f2f2; padding: 0; }}
    .sort-button {{ background: transparent; border: 0; color: inherit; cursor: pointer; font: inherit; padding: .5rem; text-align: left; width: 100%; }}
    .sort-button:focus-visible {{ outline: 2px solid #005a9c; outline-offset: -2px; }}
    section {{ margin: 2rem 0; overflow-x: auto; }}
  </style>
</head>
<body>
  <main>
    <h1>Xbox 互換タイトルのセール情報</h1>
    <p>更新: {updated_at} / 商品ID照会: {product_count}件</p>
    {"".join(sections)}
    {sort_script}
  </main>
</body>
</html>
"""


def main(html_output=None):
    backward_compatibility_ids = get_backward_compatibility_ids()
    original_xbox_ids = set(backward_compatibility_ids["xboxOG"])
    xbox360_ids = set(backward_compatibility_ids["xbox360"])
    product_ids = list(
        dict.fromkeys(
            get_catalog_ids()
            + sorted(original_xbox_ids)
            + sorted(xbox360_ids)
        )
    )
    print(f"取得ID数: {len(product_ids)}件。価格情報を照会中...\n")

    products = get_product_details(product_ids)
    classified = {"オリジナル Xbox": [], "Xbox 360": []}

    for product in products:
        platform = get_platform(product, original_xbox_ids, xbox360_ids)
        if platform:
            classified[platform].append(product)

    if html_output:
        html_output.parent.mkdir(parents=True, exist_ok=True)
        html_output.write_text(
            render_html(classified, len(product_ids)),
            encoding="utf-8",
        )
        print(f"GitHub Pages 用 HTML を生成しました: {html_output}")
        return

    print_product_list("オリジナル Xbox", classified["オリジナル Xbox"])
    print_product_list("Xbox 360", classified["Xbox 360"])

    sale_count = sum(
        get_sale_info(product)["on_sale"]
        for platform_products in classified.values()
        for product in platform_products
    )
    print(f"\n完了（互換タイトルのセール対象: {sale_count}件）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--html-output",
        type=Path,
        help="指定先に GitHub Pages 用の HTML を生成します",
    )
    args = parser.parse_args()
    main(args.html_output)

