import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json"
}

SIGLS_API_URL = "https://" + "catalog.gamepass.com" + "/sigls/v2"
CATALOG_API_URL = "https://" + "displaycatalog.mp.microsoft.com" + "/v7.0/products"
STORE_BASE_URL = "https://" + "www.xbox.com" + "/ja-jp/games/store/p/"

# 初代 Xbox の互換パッケージ一覧には Xbox 360 互換パッケージと共通の表記が使われるため、
# 確定できる初代 Xbox タイトルだけ明示的に保持する。
ORIGINAL_XBOX_IDS = {
    "BV83SM3191S5",  # カメオ
    "BXVCFBJBNS17",  # マインドロール/The Elder Scrolls III: Morrowind
    "C2P985H1H42H",  # Fuzion Frenzy
    "C2Q32JM0BPZL",  # Fable Anniversary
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

    if product["ProductId"] in ORIGINAL_XBOX_IDS:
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


def main():
    product_ids = get_catalog_ids()
    print(f"取得ID数: {len(product_ids)}件。価格情報を照会中...\n")

    products = get_product_details(product_ids)
    classified = {"オリジナル Xbox": [], "Xbox 360": []}

    for product in products:
        platform = get_platform(product)
        if platform:
            classified[platform].append(product)

    print_product_list("オリジナル Xbox", classified["オリジナル Xbox"])
    print_product_list("Xbox 360", classified["Xbox 360"])

    sale_count = sum(
        get_sale_info(product)["on_sale"]
        for platform_products in classified.values()
        for product in platform_products
    )
    print(f"\n完了（互換タイトルのセール対象: {sale_count}件）")


if __name__ == "__main__":
    main()

