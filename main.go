package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"html/template"
	"io"
	"math"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	siglsAPIURL              = "https://catalog.gamepass.com/sigls/v2"
	catalogAPIURL            = "https://displaycatalog.mp.microsoft.com/v7.0/products"
	storeBaseURL             = "https://www.xbox.com/ja-jp/games/store/p/"
	backwardCompatibilityURL = "https://www.xbox.com/en-US/games/backward-compatibility/js/xcat-bi-urls2.json"
	userAgent                = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
	productBatchSize         = 50
)

var (
	siglIDs = []string{
		"95f39cf3-48ec-4d3c-83e6-a7f6916fbdfe",
		"f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e",
		"29a81209-df6f-41fd-a528-2ae6b91f719c",
	}
	compatibilityPattern = regexp.MustCompile(`gameIdArrays\["(xbox360|xboxOG)"\]\s*=\s*(\[[^\]]*\])\s*;`)
)

const sortScript = `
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
`

type BackwardCompatibilityIDs struct {
	Xbox360 []string
	XboxOG  []string
}

type Platform int

const (
	OriginalXbox Platform = iota
	Xbox360
)

func (p Platform) label() string {
	if p == OriginalXbox {
		return "オリジナル Xbox"
	}
	return "Xbox 360"
}

type ClassifiedProducts struct {
	OriginalXbox []Product
	Xbox360      []Product
}

type siglItem struct {
	ID *string `json:"id"`
}

type catalogResponse struct {
	Products []Product `json:"Products"`
}

type Product struct {
	ProductID                string                `json:"ProductId"`
	LocalizedProperties      []localizedProperties `json:"LocalizedProperties"`
	Properties               productProperties     `json:"Properties"`
	DisplaySkuAvailabilities []skuAvailability     `json:"DisplaySkuAvailabilities"`
}

type localizedProperties struct {
	ProductTitle *string `json:"ProductTitle"`
}

type productProperties struct {
	PackageFamilyName string `json:"PackageFamilyName"`
}

type skuAvailability struct {
	Availabilities []availability `json:"Availabilities"`
}

type availability struct {
	Actions             []string             `json:"Actions"`
	OrderManagementData *orderManagementData `json:"OrderManagementData"`
	Conditions          *conditions          `json:"Conditions"`
}

type orderManagementData struct {
	Price *price `json:"Price"`
}

type price struct {
	ListPrice *float64 `json:"ListPrice"`
	MSRP      *float64 `json:"MSRP"`
}

type conditions struct {
	EndDate *string `json:"EndDate"`
}

type SaleInfo struct {
	Discount  uint
	ListPrice float64
	MSRP      float64
	EndDate   string
}

func (p Product) title() (string, error) {
	for _, localized := range p.LocalizedProperties {
		if localized.ProductTitle != nil && *localized.ProductTitle != "" {
			return *localized.ProductTitle, nil
		}
	}
	return "", fmt.Errorf("Japanese title missing for product %s", p.ProductID)
}

func newHTTPClient() *http.Client {
	return &http.Client{Timeout: 15 * time.Second}
}

func newRequest(client *http.Client, target string) (*http.Response, error) {
	req, err := http.NewRequest(http.MethodGet, target, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", userAgent)
	return client.Do(req)
}

func checkResponse(response *http.Response) error {
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		response.Body.Close()
		return fmt.Errorf("unexpected HTTP status: %s", response.Status)
	}
	return nil
}

func getCatalogIDs(client *http.Client) ([]string, error) {
	var ids []string
	seen := make(map[string]struct{})
	for _, siglID := range siglIDs {
		query := url.Values{
			"id":       {siglID},
			"language": {"ja"},
			"market":   {"jp"},
		}
		response, err := newRequest(client, siglsAPIURL+"?"+query.Encode())
		if err != nil {
			return nil, fmt.Errorf("request SIGL %s: %w", siglID, err)
		}
		if err := checkResponse(response); err != nil {
			return nil, fmt.Errorf("SIGL request failed: %s: %w", siglID, err)
		}
		var items []siglItem
		err = json.NewDecoder(response.Body).Decode(&items)
		response.Body.Close()
		if err != nil {
			return nil, fmt.Errorf("parse SIGL response %s: %w", siglID, err)
		}
		for _, item := range items {
			if item.ID != nil {
				ids = appendUniqueID(ids, seen, *item.ID)
			}
		}
	}
	return ids, nil
}

func getBackwardCompatibilityIDs(client *http.Client) (BackwardCompatibilityIDs, error) {
	response, err := newRequest(client, backwardCompatibilityURL)
	if err != nil {
		return BackwardCompatibilityIDs{}, fmt.Errorf("request Xbox backward-compatibility lists: %w", err)
	}
	if err := checkResponse(response); err != nil {
		return BackwardCompatibilityIDs{}, fmt.Errorf("Xbox backward-compatibility list request failed: %w", err)
	}
	defer response.Body.Close()
	script, err := io.ReadAll(response.Body)
	if err != nil {
		return BackwardCompatibilityIDs{}, fmt.Errorf("read Xbox backward-compatibility list response: %w", err)
	}
	return parseBackwardCompatibilityIDs(string(script))
}

func parseBackwardCompatibilityIDs(script string) (BackwardCompatibilityIDs, error) {
	var ids BackwardCompatibilityIDs
	foundXbox360, foundXboxOG := false, false
	for _, captures := range compatibilityPattern.FindAllStringSubmatch(script, -1) {
		var productIDs []string
		if err := json.Unmarshal([]byte(captures[2]), &productIDs); err != nil {
			return BackwardCompatibilityIDs{}, fmt.Errorf("parse Xbox compatibility list %s: %w", captures[1], err)
		}
		unique := make(map[string]struct{}, len(productIDs))
		list := make([]string, 0, len(productIDs))
		for _, id := range productIDs {
			id = strings.ToUpper(id)
			if _, found := unique[id]; !found {
				unique[id] = struct{}{}
				list = append(list, id)
			}
		}
		sort.Strings(list)
		switch captures[1] {
		case "xbox360":
			ids.Xbox360 = list
			foundXbox360 = true
		case "xboxOG":
			ids.XboxOG = list
			foundXboxOG = true
		}
	}
	if !foundXbox360 || !foundXboxOG {
		return BackwardCompatibilityIDs{}, fmt.Errorf(
			"Xbox backward-compatibility lists missing (xbox360: %t, xboxOG: %t)",
			foundXbox360, foundXboxOG,
		)
	}
	return ids, nil
}

func appendUniqueID(ids []string, seen map[string]struct{}, id string) []string {
	id = strings.ToUpper(id)
	if _, found := seen[id]; !found {
		seen[id] = struct{}{}
		return append(ids, id)
	}
	return ids
}

func mergeProductIDs(ids []string, compatibilityIDs BackwardCompatibilityIDs) []string {
	merged := make([]string, 0, len(ids)+len(compatibilityIDs.XboxOG)+len(compatibilityIDs.Xbox360))
	seen := make(map[string]struct{}, cap(merged))
	for _, id := range ids {
		merged = appendUniqueID(merged, seen, id)
	}
	for _, id := range compatibilityIDs.XboxOG {
		merged = appendUniqueID(merged, seen, id)
	}
	for _, id := range compatibilityIDs.Xbox360 {
		merged = appendUniqueID(merged, seen, id)
	}
	return merged
}

func getProductDetails(client *http.Client, productIDs []string) ([]Product, error) {
	var products []Product
	for start := 0; start < len(productIDs); start += productBatchSize {
		end := min(start+productBatchSize, len(productIDs))
		query := url.Values{
			"bigIds":    {strings.Join(productIDs[start:end], ",")},
			"market":    {"JP"},
			"languages": {"ja-jp"},
			"MS-CV":     {"DGU1mcuYo0WMMp+F.1"},
		}
		response, err := newRequest(client, catalogAPIURL+"?"+query.Encode())
		if err != nil {
			return nil, fmt.Errorf("request product batch (%d IDs): %w", end-start, err)
		}
		if err := checkResponse(response); err != nil {
			return nil, fmt.Errorf("Display Catalog request failed: %w", err)
		}
		var batch catalogResponse
		err = json.NewDecoder(response.Body).Decode(&batch)
		response.Body.Close()
		if err != nil {
			return nil, fmt.Errorf("parse Display Catalog response: %w", err)
		}
		for _, product := range batch.Products {
			if product.ProductID == "" {
				return nil, fmt.Errorf("Display Catalog product is missing ProductId")
			}
		}
		products = append(products, batch.Products...)
	}
	return products, nil
}

func classifyPlatform(product Product, compatibilityIDs BackwardCompatibilityIDs) (Platform, bool) {
	productID := strings.ToUpper(product.ProductID)
	if containsID(compatibilityIDs.XboxOG, productID) {
		return OriginalXbox, true
	}
	if containsID(compatibilityIDs.Xbox360, productID) ||
		strings.Contains(product.Properties.PackageFamilyName, "Xbox360BackwardCompatibil") {
		return Xbox360, true
	}
	return 0, false
}

func containsID(ids []string, target string) bool {
	for _, id := range ids {
		if id == target {
			return true
		}
	}
	return false
}

func getSaleInfo(product Product) *SaleInfo {
	if len(product.DisplaySkuAvailabilities) == 0 {
		return nil
	}
	var selected *availability
	for i := range product.DisplaySkuAvailabilities[0].Availabilities {
		candidate := &product.DisplaySkuAvailabilities[0].Availabilities[i]
		for _, action := range candidate.Actions {
			if action == "Purchase" {
				selected = candidate
				break
			}
		}
		if selected != nil {
			break
		}
	}
	if selected == nil || selected.OrderManagementData == nil ||
		selected.OrderManagementData.Price == nil {
		return nil
	}
	currentPrice := selected.OrderManagementData.Price
	if currentPrice.ListPrice == nil || currentPrice.MSRP == nil ||
		*currentPrice.ListPrice >= *currentPrice.MSRP {
		return nil
	}
	endDate := "不明"
	if selected.Conditions != nil && selected.Conditions.EndDate != nil {
		endDate = *selected.Conditions.EndDate
	}
	return &SaleInfo{
		Discount:  uint(math.RoundToEven((1 - *currentPrice.ListPrice / *currentPrice.MSRP) * 100)),
		ListPrice: *currentPrice.ListPrice,
		MSRP:      *currentPrice.MSRP,
		EndDate:   endDate,
	}
}

type saleProduct struct {
	Product Product
	Sale    SaleInfo
	Title   string
}

func saleProducts(products []Product) ([]saleProduct, error) {
	var sales []saleProduct
	for _, product := range products {
		sale := getSaleInfo(product)
		if sale == nil {
			continue
		}
		title, err := product.title()
		if err != nil {
			return nil, err
		}
		sales = append(sales, saleProduct{Product: product, Sale: *sale, Title: title})
	}
	return sales, nil
}

func formatYen(amount float64) string {
	digits := strconv.FormatInt(int64(math.Trunc(amount)), 10)
	if len(digits) > 3 {
		var formatted strings.Builder
		for i, digit := range digits {
			if i > 0 && (len(digits)-i)%3 == 0 {
				formatted.WriteByte(',')
			}
			formatted.WriteRune(digit)
		}
		digits = formatted.String()
	}
	return "¥" + digits
}

func printProductList(out io.Writer, label string, products []Product) error {
	sales, err := saleProducts(products)
	if err != nil {
		return err
	}
	if _, err := fmt.Fprintf(out, "\n## %s セール中（%d件）\n", label, len(sales)); err != nil {
		return err
	}
	if len(sales) == 0 {
		_, err := fmt.Fprintln(out, "該当なし")
		return err
	}
	for _, item := range sales {
		if _, err := fmt.Fprintf(out, "[セール中] 【%d%% OFF】%s\n", item.Sale.Discount, item.Title); err != nil {
			return err
		}
		if _, err := fmt.Fprintf(out, "  価格: %s (定価: %s)\n", formatYen(item.Sale.ListPrice), formatYen(item.Sale.MSRP)); err != nil {
			return err
		}
		if _, err := fmt.Fprintf(out, "  終了: %s\n", item.Sale.EndDate); err != nil {
			return err
		}
		if _, err := fmt.Fprintf(out, "  URL : %s%s\n", storeBaseURL, item.Product.ProductID); err != nil {
			return err
		}
	}
	return nil
}

func updatedAtJST() string {
	return time.Now().In(time.FixedZone("JST", 9*60*60)).Format("2006-01-02 15:04 JST")
}

type htmlRow struct {
	Discount   uint
	Title      string
	ProductID  string
	PriceValue string
	PriceText  string
	EndDate    string
}

type sectionData struct {
	Label string
	Rows  []htmlRow
}

type pageData struct {
	UpdatedAt    string
	ProductCount int
	OriginalXbox sectionData
	Xbox360      sectionData
}

const pageTemplateText = `<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Xbox 互換タイトルのセール情報</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1100px; padding: 0 1rem; }
    table { border-collapse: collapse; width: 100%; }
    th, td { border: 1px solid #ccc; padding: .5rem; text-align: left; }
    th { background: #f2f2f2; padding: 0; }
    .sort-button { background: transparent; border: 0; color: inherit; cursor: pointer; font: inherit; padding: .5rem; text-align: left; width: 100%; }
    .sort-button:focus-visible { outline: 2px solid #005a9c; outline-offset: -2px; }
    section { margin: 2rem 0; overflow-x: auto; }
  </style>
</head>
<body>
  <main>
    <h1>Xbox 互換タイトルのセール情報</h1>
    <p>更新: {{.UpdatedAt}} / 商品ID照会: {{.ProductCount}}件</p>
    {{template "section" .OriginalXbox}}
    {{template "section" .Xbox360}}
    <script>
` + sortScript + `    </script>
  </main>
</body>
</html>
{{define "section"}}<section><h2>{{.Label}} セール中 ({{len .Rows}}件)</h2>
<table><thead><tr>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">状態<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">タイトル<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">価格<span class="sort-indicator" aria-hidden="true"></span></button></th>
<th scope="col" aria-sort="none"><button type="button" class="sort-button">セール終了<span class="sort-indicator" aria-hidden="true"></span></button></th>
</tr></thead><tbody>
{{if .Rows}}{{range .Rows}}<tr>
<td data-sort-type="number" data-sort-value="{{.Discount}}">セール中 ({{.Discount}}% OFF)</td>
<td><a href="` + storeBaseURL + `{{.ProductID}}">{{.Title}}</a></td>
<td data-sort-type="number" data-sort-value="{{.PriceValue}}">{{.PriceText}}</td>
<td data-sort-value="{{.EndDate}}">{{.EndDate}}</td>
</tr>{{end}}{{else}}<tr><td colspan="4">該当タイトルなし</td></tr>{{end}}
</tbody></table></section>
{{end}}`

var pageTemplate = template.Must(template.New("page").Parse(pageTemplateText))

func buildSection(label string, products []Product) (sectionData, error) {
	sales, err := saleProducts(products)
	if err != nil {
		return sectionData{}, err
	}
	section := sectionData{Label: label, Rows: make([]htmlRow, 0, len(sales))}
	for _, item := range sales {
		section.Rows = append(section.Rows, htmlRow{
			Discount:   item.Sale.Discount,
			Title:      item.Title,
			ProductID:  item.Product.ProductID,
			PriceValue: strconv.FormatFloat(item.Sale.ListPrice, 'f', -1, 64),
			PriceText:  fmt.Sprintf("%s (定価: %s)", formatYen(item.Sale.ListPrice), formatYen(item.Sale.MSRP)),
			EndDate:    item.Sale.EndDate,
		})
	}
	return section, nil
}

func renderHTML(classified ClassifiedProducts, productCount int) (string, error) {
	originalXbox, err := buildSection(OriginalXbox.label(), classified.OriginalXbox)
	if err != nil {
		return "", err
	}
	xbox360, err := buildSection(Xbox360.label(), classified.Xbox360)
	if err != nil {
		return "", err
	}
	data := pageData{
		UpdatedAt:    updatedAtJST(),
		ProductCount: productCount,
		OriginalXbox: originalXbox,
		Xbox360:      xbox360,
	}
	var output strings.Builder
	if err := pageTemplate.Execute(&output, data); err != nil {
		return "", fmt.Errorf("render HTML: %w", err)
	}
	return output.String(), nil
}

func run(htmlOutput string, out io.Writer) error {
	client := newHTTPClient()
	compatibilityIDs, err := getBackwardCompatibilityIDs(client)
	if err != nil {
		return err
	}
	catalogIDs, err := getCatalogIDs(client)
	if err != nil {
		return err
	}
	productIDs := mergeProductIDs(catalogIDs, compatibilityIDs)
	if _, err := fmt.Fprintf(out, "取得ID数: %d件。価格情報を照会中...\n\n", len(productIDs)); err != nil {
		return err
	}
	products, err := getProductDetails(client, productIDs)
	if err != nil {
		return err
	}
	classified := ClassifiedProducts{}
	for _, product := range products {
		if platform, ok := classifyPlatform(product, compatibilityIDs); ok {
			if platform == OriginalXbox {
				classified.OriginalXbox = append(classified.OriginalXbox, product)
			} else {
				classified.Xbox360 = append(classified.Xbox360, product)
			}
		}
	}
	if htmlOutput != "" {
		if parent := filepath.Dir(htmlOutput); parent != "." {
			if err := os.MkdirAll(parent, 0o755); err != nil {
				return fmt.Errorf("create output directory %s: %w", parent, err)
			}
		}
		html, err := renderHTML(classified, len(productIDs))
		if err != nil {
			return err
		}
		if err := os.WriteFile(htmlOutput, []byte(html), 0o644); err != nil {
			return fmt.Errorf("write HTML output %s: %w", htmlOutput, err)
		}
		_, err = fmt.Fprintf(out, "GitHub Pages 用 HTML を生成しました: %s\n", htmlOutput)
		return err
	}
	if err := printProductList(out, OriginalXbox.label(), classified.OriginalXbox); err != nil {
		return err
	}
	if err := printProductList(out, Xbox360.label(), classified.Xbox360); err != nil {
		return err
	}
	saleCount := 0
	for _, products := range [][]Product{classified.OriginalXbox, classified.Xbox360} {
		for _, product := range products {
			if getSaleInfo(product) != nil {
				saleCount++
			}
		}
	}
	_, err = fmt.Fprintf(out, "\n完了（互換タイトルのセール対象: %d件）\n", saleCount)
	return err
}

func main() {
	htmlOutput := flag.String("html-output", "", "Write the generated HTML to PATH")
	flag.Parse()
	if err := run(*htmlOutput, os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
