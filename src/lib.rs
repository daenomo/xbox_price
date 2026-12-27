use anyhow::{Context, Result, anyhow, bail};
use chrono::{FixedOffset, Utc};
use html_escape::{encode_double_quoted_attribute, encode_text};
use regex::Regex;
use reqwest::blocking::Client;
use reqwest::header::{ACCEPT, HeaderMap, HeaderValue};
use serde::Deserialize;
use std::collections::{BTreeSet, HashSet};
use std::fs;
use std::time::Duration;

const SIGLS_API_URL: &str = concat!("https://", "catalog.gamepass.com", "/sigls/v2");
const CATALOG_API_URL: &str = concat!(
    "https://",
    "displaycatalog.mp.microsoft.com",
    "/v7.0/products"
);
const STORE_BASE_URL: &str = concat!("https://", "www.xbox.com", "/ja-jp/games/store/p/");
const BACKWARD_COMPATIBILITY_IDS_URL: &str = concat!(
    "https://",
    "www.xbox.com",
    "/en-US/games/backward-compatibility/js/xcat-bi-urls2.json"
);
const USER_AGENT: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const SIGL_IDS: [&str; 3] = [
    "95f39cf3-48ec-4d3c-83e6-a7f6916fbdfe",
    "f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e",
    "29a81209-df6f-41fd-a528-2ae6b91f719c",
];
const PRODUCT_BATCH_SIZE: usize = 50;
const SORT_SCRIPT: &str = r#"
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
"#;

#[derive(Debug, Default, PartialEq, Eq)]
struct BackwardCompatibilityIds {
    xbox360: BTreeSet<String>,
    xbox_og: BTreeSet<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Platform {
    OriginalXbox,
    Xbox360,
}

impl Platform {
    fn label(self) -> &'static str {
        match self {
            Self::OriginalXbox => "オリジナル Xbox",
            Self::Xbox360 => "Xbox 360",
        }
    }
}

#[derive(Debug, Default)]
struct ClassifiedProducts {
    original_xbox: Vec<Product>,
    xbox360: Vec<Product>,
}

#[derive(Debug, Deserialize)]
struct SiglItem {
    #[serde(default)]
    id: Option<String>,
}

#[derive(Debug, Deserialize)]
struct CatalogResponse {
    #[serde(rename = "Products", default)]
    products: Vec<Product>,
}

#[derive(Debug, Deserialize)]
struct Product {
    #[serde(rename = "ProductId")]
    product_id: String,
    #[serde(rename = "LocalizedProperties", default)]
    localized_properties: Vec<LocalizedProperties>,
    #[serde(rename = "Properties", default)]
    properties: ProductProperties,
    #[serde(rename = "DisplaySkuAvailabilities", default)]
    display_sku_availabilities: Vec<SkuAvailability>,
}

impl Product {
    fn title(&self) -> Result<&str> {
        self.localized_properties
            .iter()
            .find_map(|properties| properties.product_title.as_deref())
            .filter(|title| !title.is_empty())
            .ok_or_else(|| anyhow!("Japanese title missing for product {}", self.product_id))
    }
}

#[derive(Debug, Deserialize)]
struct LocalizedProperties {
    #[serde(rename = "ProductTitle", default)]
    product_title: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct ProductProperties {
    #[serde(rename = "PackageFamilyName")]
    package_family_name: String,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct SkuAvailability {
    #[serde(rename = "Availabilities")]
    availabilities: Vec<Availability>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct Availability {
    #[serde(rename = "Actions")]
    actions: Vec<String>,
    #[serde(rename = "OrderManagementData")]
    order_management_data: Option<OrderManagementData>,
    #[serde(rename = "Conditions")]
    conditions: Option<Conditions>,
}

#[derive(Debug, Deserialize)]
struct OrderManagementData {
    #[serde(rename = "Price")]
    price: Option<Price>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct Price {
    #[serde(rename = "ListPrice")]
    list_price: Option<f64>,
    #[serde(rename = "MSRP")]
    msrp: Option<f64>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct Conditions {
    #[serde(rename = "EndDate")]
    end_date: Option<String>,
}

#[derive(Debug, PartialEq)]
struct SaleInfo {
    discount: u32,
    list_price: f64,
    msrp: f64,
    end_date: String,
}

fn build_client() -> Result<Client> {
    let mut headers = HeaderMap::new();
    headers.insert(ACCEPT, HeaderValue::from_static("application/json"));

    Client::builder()
        .default_headers(headers)
        .timeout(Duration::from_secs(15))
        .user_agent(USER_AGENT)
        .build()
        .context("build HTTP client")
}

fn insert_unique(ids: &mut Vec<String>, seen: &mut HashSet<String>, id: String) {
    let id = id.to_ascii_uppercase();
    if seen.insert(id.clone()) {
        ids.push(id);
    }
}

fn get_catalog_ids(client: &Client) -> Result<Vec<String>> {
    let mut ids = Vec::new();
    let mut seen = HashSet::new();

    for sigl_id in SIGL_IDS {
        let response = client
            .get(SIGLS_API_URL)
            .query(&[("id", sigl_id), ("language", "ja"), ("market", "jp")])
            .send()
            .with_context(|| format!("request SIGL {sigl_id}"))?
            .error_for_status()
            .with_context(|| format!("SIGL request failed: {sigl_id}"))?;
        let items: Vec<SiglItem> = response
            .json()
            .with_context(|| format!("parse SIGL response: {sigl_id}"))?;

        for id in items.into_iter().filter_map(|item| item.id) {
            insert_unique(&mut ids, &mut seen, id);
        }
    }

    Ok(ids)
}

fn get_backward_compatibility_ids(client: &Client) -> Result<BackwardCompatibilityIds> {
    let script = client
        .get(BACKWARD_COMPATIBILITY_IDS_URL)
        .send()
        .context("request Xbox backward-compatibility lists")?
        .error_for_status()
        .context("Xbox backward-compatibility list request failed")?
        .text()
        .context("read Xbox backward-compatibility list response")?;

    parse_backward_compatibility_ids(&script)
}

fn parse_backward_compatibility_ids(script: &str) -> Result<BackwardCompatibilityIds> {
    let pattern = Regex::new(r#"gameIdArrays\["(xbox360|xboxOG)"\]\s*=\s*(\[[^\]]*\])\s*;"#)?;
    let mut ids = BackwardCompatibilityIds::default();
    let mut found_xbox360 = false;
    let mut found_xbox_og = false;

    for captures in pattern.captures_iter(script) {
        let generation = &captures[1];
        let product_ids: Vec<String> = serde_json::from_str(&captures[2])
            .with_context(|| format!("parse Xbox compatibility list: {generation}"))?;
        let product_ids = product_ids
            .into_iter()
            .map(|id| id.to_ascii_uppercase())
            .collect();

        match generation {
            "xbox360" => {
                ids.xbox360 = product_ids;
                found_xbox360 = true;
            }
            "xboxOG" => {
                ids.xbox_og = product_ids;
                found_xbox_og = true;
            }
            _ => unreachable!("regex only matches known generations"),
        }
    }

    if !found_xbox360 || !found_xbox_og {
        bail!(
            "Xbox backward-compatibility lists missing (xbox360: {found_xbox360}, xboxOG: {found_xbox_og})"
        );
    }
    Ok(ids)
}

fn merge_product_ids(
    ids: Vec<String>,
    compatibility_ids: &BackwardCompatibilityIds,
) -> Vec<String> {
    let mut merged = Vec::new();
    let mut seen = HashSet::new();
    for id in ids.into_iter().chain(
        compatibility_ids
            .xbox_og
            .iter()
            .chain(compatibility_ids.xbox360.iter())
            .cloned(),
    ) {
        insert_unique(&mut merged, &mut seen, id);
    }
    merged
}

fn get_product_details(client: &Client, product_ids: &[String]) -> Result<Vec<Product>> {
    let mut products = Vec::new();

    for batch in product_ids.chunks(PRODUCT_BATCH_SIZE) {
        let big_ids = batch.join(",");
        let response = client
            .get(CATALOG_API_URL)
            .query(&[
                ("bigIds", big_ids.as_str()),
                ("market", "JP"),
                ("languages", "ja-jp"),
                ("MS-CV", "DGU1mcuYo0WMMp+F.1"),
            ])
            .send()
            .with_context(|| format!("request product batch ({} IDs)", batch.len()))?
            .error_for_status()
            .context("Display Catalog request failed")?;
        let batch_response: CatalogResponse =
            response.json().context("parse Display Catalog response")?;
        products.extend(batch_response.products);
    }

    Ok(products)
}

fn classify_platform(
    product: &Product,
    compatibility_ids: &BackwardCompatibilityIds,
) -> Option<Platform> {
    let product_id = product.product_id.to_ascii_uppercase();
    if compatibility_ids.xbox_og.contains(&product_id) {
        return Some(Platform::OriginalXbox);
    }
    if compatibility_ids.xbox360.contains(&product_id)
        || product
            .properties
            .package_family_name
            .contains("Xbox360BackwardCompatibil")
    {
        return Some(Platform::Xbox360);
    }
    None
}

fn get_sale_info(product: &Product) -> Option<SaleInfo> {
    let availability = product
        .display_sku_availabilities
        .first()?
        .availabilities
        .iter()
        .find(|availability| {
            availability
                .actions
                .iter()
                .any(|action| action == "Purchase")
        })?;
    let price = availability
        .order_management_data
        .as_ref()?
        .price
        .as_ref()?;
    let list_price = price.list_price?;
    let msrp = price.msrp?;

    if list_price >= msrp {
        return None;
    }

    Some(SaleInfo {
        discount: ((1.0 - list_price / msrp) * 100.0).round_ties_even() as u32,
        list_price,
        msrp,
        end_date: availability
            .conditions
            .as_ref()
            .and_then(|conditions| conditions.end_date.clone())
            .unwrap_or_else(|| "不明".to_string()),
    })
}

fn sale_products(products: &[Product]) -> Vec<(&Product, SaleInfo)> {
    products
        .iter()
        .filter_map(|product| get_sale_info(product).map(|sale| (product, sale)))
        .collect()
}

fn format_yen(price: f64) -> String {
    let digits = (price.trunc() as u64).to_string();
    let mut formatted = String::with_capacity(digits.len() + digits.len() / 3);

    for (index, digit) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index) % 3 == 0 {
            formatted.push(',');
        }
        formatted.push(digit);
    }

    format!("¥{formatted}")
}

fn print_product_list(label: &str, products: &[Product]) -> Result<()> {
    let sales = sale_products(products);
    println!("\n## {label} セール中（{}件）", sales.len());
    if sales.is_empty() {
        println!("該当なし");
        return Ok(());
    }

    for (product, sale) in sales {
        println!("[セール中] 【{}% OFF】{}", sale.discount, product.title()?);
        println!(
            "  価格: {} (定価: {})",
            format_yen(sale.list_price),
            format_yen(sale.msrp)
        );
        println!("  終了: {}", sale.end_date);
        println!("  URL : {STORE_BASE_URL}{}", product.product_id);
    }

    Ok(())
}

fn updated_at_jst() -> String {
    let jst = FixedOffset::east_opt(9 * 60 * 60).expect("valid Japan UTC offset");
    Utc::now()
        .with_timezone(&jst)
        .format("%Y-%m-%d %H:%M JST")
        .to_string()
}

fn render_section(label: &str, products: &[Product]) -> Result<String> {
    let sales = sale_products(products);
    let mut rows = Vec::new();

    for (product, sale) in &sales {
        let title = encode_text(product.title()?);
        let product_id = encode_double_quoted_attribute(&product.product_id);
        let raw_url = format!("{STORE_BASE_URL}{product_id}");
        let url = encode_double_quoted_attribute(&raw_url);
        let status = format!("セール中 ({}% OFF)", sale.discount);
        let price = format!(
            "{} (定価: {})",
            format_yen(sale.list_price),
            format_yen(sale.msrp)
        );
        let end_date = encode_text(&sale.end_date);
        let sort_end_date = encode_double_quoted_attribute(&sale.end_date);

        rows.push(format!(
            "<tr>\
             <td data-sort-type=\"number\" data-sort-value=\"{}\">{status}</td>\
             <td><a href=\"{url}\">{title}</a></td>\
             <td data-sort-type=\"number\" data-sort-value=\"{}\">{price}</td>\
             <td data-sort-value=\"{sort_end_date}\">{end_date}</td>\
             </tr>",
            sale.discount, sale.list_price
        ));
    }

    let table_body = if rows.is_empty() {
        "<tr><td colspan=\"4\">該当タイトルなし</td></tr>".to_string()
    } else {
        rows.join("\n")
    };
    let label = encode_text(label);

    Ok(format!(
        r#"<section><h2>{label} セール中 ({}件)</h2>
<table><thead><tr>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">状態<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">タイトル<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">価格<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">セール終了<span class="sort-indicator" aria-hidden="true"></span></button></th>
</tr></thead><tbody>{table_body}</tbody></table></section>"#,
        sales.len()
    ))
}

fn render_html(classified: &ClassifiedProducts, product_count: usize) -> Result<String> {
    let original_xbox = render_section(Platform::OriginalXbox.label(), &classified.original_xbox)?;
    let xbox360 = render_section(Platform::Xbox360.label(), &classified.xbox360)?;

    Ok(format!(
        r#"<!doctype html>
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
    <p>更新: {} / 商品ID照会: {product_count}件</p>
    {original_xbox}
    {xbox360}
    {SORT_SCRIPT}
  </main>
</body>
</html>"#,
        updated_at_jst()
    ))
}

pub fn run(html_output: Option<std::path::PathBuf>) -> Result<()> {
    let client = build_client()?;
    let compatibility_ids = get_backward_compatibility_ids(&client)?;
    let product_ids = merge_product_ids(get_catalog_ids(&client)?, &compatibility_ids);
    println!("取得ID数: {}件。価格情報を照会中...\n", product_ids.len());

    let products = get_product_details(&client, &product_ids)?;
    let mut classified = ClassifiedProducts::default();
    for product in products {
        match classify_platform(&product, &compatibility_ids) {
            Some(Platform::OriginalXbox) => classified.original_xbox.push(product),
            Some(Platform::Xbox360) => classified.xbox360.push(product),
            None => {}
        }
    }

    if let Some(path) = html_output {
        if let Some(parent) = path
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
        {
            fs::create_dir_all(parent)
                .with_context(|| format!("create output directory {}", parent.display()))?;
        }
        fs::write(&path, render_html(&classified, product_ids.len())?)
            .with_context(|| format!("write HTML output {}", path.display()))?;
        println!("GitHub Pages 用 HTML を生成しました: {}", path.display());
        return Ok(());
    }

    print_product_list(Platform::OriginalXbox.label(), &classified.original_xbox)?;
    print_product_list(Platform::Xbox360.label(), &classified.xbox360)?;

    let sale_count =
        sale_products(&classified.original_xbox).len() + sale_products(&classified.xbox360).len();
    println!("\n完了（互換タイトルのセール対象: {sale_count}件）");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_and_deduplicates_generation_ids() {
        let script = r#"
            gameIdArrays["xbox360"] = ["bvmnmc4j8klh", "SECOND", "SECOND"];
            gameIdArrays["xboxOG"] = ["ORIGINAL"];
        "#;

        let ids = parse_backward_compatibility_ids(script).unwrap();

        assert_eq!(
            ids.xbox360,
            BTreeSet::from(["BVMNMC4J8KLH".to_string(), "SECOND".to_string()])
        );
        assert_eq!(ids.xbox_og, BTreeSet::from(["ORIGINAL".to_string()]));
    }

    #[test]
    fn reports_missing_generation_list() {
        let error =
            parse_backward_compatibility_ids(r#"gameIdArrays["xbox360"] = ["BVMNMC4J8KLH"];"#)
                .unwrap_err();

        assert!(error.to_string().contains("xboxOG"));
    }

    #[test]
    fn merges_catalog_and_compatibility_ids_once() {
        let compatibility_ids = BackwardCompatibilityIds {
            xbox360: BTreeSet::from(["BVMNMC4J8KLH".to_string()]),
            xbox_og: BTreeSet::from(["ORIGINAL".to_string()]),
        };

        let ids = merge_product_ids(
            vec!["catalog".to_string(), "BVMNMC4J8KLH".to_string()],
            &compatibility_ids,
        );

        assert_eq!(ids, ["CATALOG", "BVMNMC4J8KLH", "ORIGINAL"]);
    }

    #[test]
    fn classifies_original_xbox_before_xbox_360() {
        let compatibility_ids = BackwardCompatibilityIds {
            xbox360: BTreeSet::from(["BVMNMC4J8KLH".to_string()]),
            xbox_og: BTreeSet::from(["BVMNMC4J8KLH".to_string()]),
        };
        let product: Product = serde_json::from_value(json!({
            "ProductId": "BVMNMC4J8KLH",
            "Properties": {}
        }))
        .unwrap();

        assert_eq!(
            classify_platform(&product, &compatibility_ids),
            Some(Platform::OriginalXbox)
        );
    }

    #[test]
    fn detects_sale_from_purchase_availability() {
        let product: Product = serde_json::from_value(json!({
            "ProductId": "BVMNMC4J8KLH",
            "DisplaySkuAvailabilities": [{
                "Availabilities": [{
                    "Actions": ["Purchase"],
                    "OrderManagementData": {
                        "Price": {"ListPrice": 169.0, "MSRP": 515.0}
                    },
                    "Conditions": {"EndDate": "2027-01-07T09:59:59Z"}
                }]
            }]
        }))
        .unwrap();

        let sale = get_sale_info(&product).unwrap();
        assert_eq!(sale.discount, 67);
        assert_eq!(sale.list_price, 169.0);
        assert_eq!(sale.msrp, 515.0);
    }

    #[test]
    fn renders_sortable_html_and_escapes_titles() {
        let product: Product = serde_json::from_value(json!({
            "ProductId": "BVMNMC4J8KLH",
            "LocalizedProperties": [{"ProductTitle": "A < B"}],
            "DisplaySkuAvailabilities": [{
                "Availabilities": [{
                    "Actions": ["Purchase"],
                    "OrderManagementData": {
                        "Price": {"ListPrice": 169.0, "MSRP": 515.0}
                    },
                    "Conditions": {"EndDate": "2027-01-07T09:59:59Z"}
                }]
            }]
        }))
        .unwrap();
        let classified = ClassifiedProducts {
            original_xbox: vec![],
            xbox360: vec![product],
        };

        let html = render_html(&classified, 1).unwrap();

        assert_eq!(html.matches("class=\"sort-button\"").count(), 8);
        assert!(html.contains("A &lt; B"));
        assert!(html.contains("data-sort-type=\"number\" data-sort-value=\"67\""));
        assert!(html.contains("new Intl.Collator"));
    }
}
