import argparse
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

# この一覧には Xbox 360 タイトルも含まれていたため、世代ごとに分けて判定する。
XBOX_360_JP_IDS = {
    "BV83SM3191S5",  # カメオ：エレメンツ オブ パワー (Xbox 360)
    "C2Q32JM0BPZL",  # Fable Anniversary (Xbox 360)
}

ORIGINAL_XBOX_JP_IDS = {
    "BXVCFBJBNS17",  # The Elder Scrolls III: Morrowind
    "C2P985H1H42H",  # Fuzion Frenzy
    "BS7SQNNRB28W",  # Armed and Dangerous
    "BRG51C5MWFSG",  # ブリンクス・ザ・タイムスイーパー (Blinx: The Time Sweeper)
    "BVFB8CBS75R6",  # Conker: Live and Reloaded
    "C4B8XR1LCXR5",  # クリムゾンスカイ: High Road To Revenge
    "9PF8WJTVFDFL",  # Disney's Chicken Little
    "BTHC2G28X9H4",  # グーリーズ (Grabbed by the Ghoulies)
    "C40FNR9XDVK5",  # ジェイド エンパイア ～翡翠の帝国 (Jade Empire)
    "C17KKS83S9GS",  # Ninja Gaiden Black
    "9MZ93MFG08SR",  # O・TO・GI ～御伽～
    "9NH8V72VTJ5K",  # O・TO・GI ～百鬼討伐絵巻～
    "C3LNP2Q4422J",  # パンツァードラグーン オルタ (Panzer Dragoon Orta)
    "C5HHPG1TXDNG",  # Psychonauts
    "C12N0W3G401J",  # Red Faction II
    "9NP7Q2SSS81W",  # Red Dead Revolver
    "9P3L7ZQDFJS5",  # Secret Weapons Over Normandy
    "9NKMR9BW2G2K",  # スター・ウォーズ エピソード3/シスの復讐
    "BS7CR1KN2W1H",  # STAR WARS Jedi Knight: Jedi Academy
    "C4HZPD19R8B8",  # STAR WARS Jedi Starfighter
    "BS8LFD7729CL",  # STAR WARS: Knights of the Old Republic
    "BQ4GD4LDGLTB",  # Star Wars KOTOR II (Knights of the Old Republic II)
    "9PHCKKLP981Q",  # STAR WARS Starfighter Special Edition
    "9N0RPHXHHM4T",  # STAR WARS The Clone Wars
    "9NLQMZP1CVTV",  # Thrillville
    "9NJBX726M8J9",  # TimeSplitters 2
    "9N51S9QZMSB6",  # TimeSplitters Future Perfect
}


# 1. コレクションAPIから商品IDリストを取得する（例: コンソール向けカタログ）
def get_catalog_ids(sigl_id="f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e", limit=None):
    params = {
        "id": sigl_id,
        "language": "ja-jp",
        "market": "JP"
    }
    res = requests.get(SIGLS_API_URL, params=params, headers=HEADERS, timeout=15)
    res.raise_for_status()
    data = res.json()
    
    # 先頭要素はメタデータなので除外し、idを持つ要素だけ抽出
    ids = [item["id"] for item in data if "id" in item]
    return ids if limit is None else ids[:limit]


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
def get_platform(product):
    properties = product.get("Properties", {})
    package_family = properties.get("PackageFamilyName", "")
    product_id = product["ProductId"].upper()

    if product_id in XBOX_360_JP_IDS:
        return "Xbox 360"
    if product_id in ORIGINAL_XBOX_JP_IDS:
        return "オリジナル Xbox"
    if "Xbox360BackwardCompatibil" in package_family:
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
    print(f"\n## {label}（{len(products)}件）")
    if not products:
        print("該当なし")
        return

    for product in products:
        title = product["LocalizedProperties"][0]["ProductTitle"]
        product_id = product["ProductId"]
        sale = get_sale_info(product)

        if sale["on_sale"]:
            print(f"[セール中] 【{sale['discount']}% OFF】{title}")
            print(
                f"  価格: ¥{int(sale['list_price']):,} "
                f"(定価: ¥{int(sale['msrp']):,})"
            )
            print(f"  終了: {sale['end_date']}")
        else:
            print(f"[通常] {title}")
        print(f"  URL : {STORE_BASE_URL}{product_id}")


def render_html(classified, product_count):
    updated_at = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M JST")
    sections = []

    for label, products in classified.items():
        rows = []
        for product in products:
            title = escape(product["LocalizedProperties"][0]["ProductTitle"])
            product_id = escape(product["ProductId"], quote=True)
            url = f"{STORE_BASE_URL}{product_id}"
            sale = get_sale_info(product)

            if sale["on_sale"]:
                status = f"セール中 ({sale['discount']}% OFF)"
                price = (
                    f"¥{int(sale['list_price']):,} "
                    f"(定価: ¥{int(sale['msrp']):,})"
                )
                end_date = escape(sale["end_date"])
            else:
                status = "通常"
                price = "-"
                end_date = "-"

            rows.append(
                "<tr>"
                f"<td>{status}</td>"
                f'<td><a href="{url}">{title}</a></td>'
                f"<td>{price}</td>"
                f"<td>{end_date}</td>"
                "</tr>"
            )

        if rows:
            table_body = "\n".join(rows)
        else:
            table_body = '<tr><td colspan="4">該当タイトルなし</td></tr>'
        sections.append(
            f"<section><h2>{escape(label)} ({len(products)}件)</h2>"
            "<table><thead><tr><th>状態</th><th>タイトル</th>"
            "<th>価格</th><th>セール終了</th></tr></thead>"
            f"<tbody>{table_body}</tbody></table></section>"
        )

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
    th {{ background: #f2f2f2; }}
    section {{ margin: 2rem 0; overflow-x: auto; }}
  </style>
</head>
<body>
  <main>
    <h1>Xbox 互換タイトルのセール情報</h1>
    <p>更新: {updated_at} / カタログ取得: {product_count}件</p>
    {"".join(sections)}
  </main>
</body>
</html>
"""


def main(html_output=None):
    product_ids = list(
        dict.fromkeys(
            get_catalog_ids() + sorted(ORIGINAL_XBOX_JP_IDS | XBOX_360_JP_IDS)
        )
    )
    print(f"取得ID数: {len(product_ids)}件。価格情報を照会中...\n")

    products = get_product_details(product_ids)
    classified = {"オリジナル Xbox": [], "Xbox 360": []}

    for product in products:
        platform = get_platform(product)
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

