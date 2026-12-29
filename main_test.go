package main

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestParseAndDeduplicateGenerationIDs(t *testing.T) {
	script := `
		gameIdArrays["xbox360"] = ["bvmnmc4j8klh", "SECOND", "SECOND"];
		gameIdArrays["xboxOG"] = ["ORIGINAL"];
	`
	ids, err := parseBackwardCompatibilityIDs(script)
	if err != nil {
		t.Fatal(err)
	}
	if got, want := strings.Join(ids.Xbox360, ","), "BVMNMC4J8KLH,SECOND"; got != want {
		t.Errorf("Xbox360 IDs = %q, want %q", got, want)
	}
	if got, want := strings.Join(ids.XboxOG, ","), "ORIGINAL"; got != want {
		t.Errorf("XboxOG IDs = %q, want %q", got, want)
	}
}

func TestParseBackwardCompatibilityReportsMissingGeneration(t *testing.T) {
	_, err := parseBackwardCompatibilityIDs(`gameIdArrays["xbox360"] = ["GAME"];`)
	if err == nil || !strings.Contains(err.Error(), "xboxOG") {
		t.Fatalf("error = %v, want missing xboxOG list", err)
	}
}

func TestMergeProductIDsDeduplicatesAndNormalizes(t *testing.T) {
	ids := mergeProductIDs(
		[]string{"catalog", "bvmnmc4j8klh"},
		BackwardCompatibilityIDs{
			Xbox360: []string{"BVMNMC4J8KLH"},
			XboxOG:  []string{"original"},
		},
	)
	if got, want := strings.Join(ids, ","), "CATALOG,BVMNMC4J8KLH,ORIGINAL"; got != want {
		t.Errorf("merged IDs = %q, want %q", got, want)
	}
}

func TestClassifiesOriginalXboxBeforeXbox360(t *testing.T) {
	ids := BackwardCompatibilityIDs{
		Xbox360: []string{"BVMNMC4J8KLH"},
		XboxOG:  []string{"BVMNMC4J8KLH"},
	}
	platform, ok := classifyPlatform(Product{ProductID: "bvmnmc4j8klh"}, ids)
	if !ok || platform != OriginalXbox {
		t.Fatalf("classification = (%v, %t), want OriginalXbox", platform, ok)
	}

	product := Product{Properties: productProperties{PackageFamilyName: "Xbox360BackwardCompatibil"}}
	platform, ok = classifyPlatform(product, BackwardCompatibilityIDs{})
	if !ok || platform != Xbox360 {
		t.Fatalf("fallback classification = (%v, %t), want Xbox360", platform, ok)
	}
}

func TestDetectsSaleFromPurchaseAvailability(t *testing.T) {
	var product Product
	err := json.Unmarshal([]byte(`{
		"ProductId": "BVMNMC4J8KLH",
		"DisplaySkuAvailabilities": [{
			"Availabilities": [{
				"Actions": ["Purchase"],
				"OrderManagementData": {
					"Price": {"ListPrice": 169, "MSRP": 515}
				},
				"Conditions": {"EndDate": "2027-01-07T09:59:59Z"}
			}]
		}]
	}`), &product)
	if err != nil {
		t.Fatal(err)
	}
	sale := getSaleInfo(product)
	if sale == nil {
		t.Fatal("expected sale information")
	}
	if sale.Discount != 67 || sale.ListPrice != 169 || sale.MSRP != 515 {
		t.Errorf("sale = %+v, want 67%% off, 169/515", sale)
	}
	if sale.EndDate != "2027-01-07T09:59:59Z" {
		t.Errorf("end date = %q", sale.EndDate)
	}
}

func TestDoesNotSkipFirstPurchasableAvailabilityWithoutPrice(t *testing.T) {
	product := Product{
		DisplaySkuAvailabilities: []skuAvailability{{
			Availabilities: []availability{
				{Actions: []string{"Purchase"}},
				{
					Actions:             []string{"Purchase"},
					OrderManagementData: &orderManagementData{Price: &price{ListPrice: floatPointer(10), MSRP: floatPointer(20)}},
				},
			},
		}},
	}
	if sale := getSaleInfo(product); sale != nil {
		t.Errorf("sale = %+v, want nil when first Purchase availability has no price", sale)
	}
}

func TestRendersSortableHTMLAndEscapesTitles(t *testing.T) {
	title := "A < B"
	classified := ClassifiedProducts{
		Xbox360: []Product{{
			ProductID:           "BVMNMC4J8KLH",
			LocalizedProperties: []localizedProperties{{ProductTitle: &title}},
			DisplaySkuAvailabilities: []skuAvailability{{
				Availabilities: []availability{{
					Actions: []string{"Purchase"},
					OrderManagementData: &orderManagementData{
						Price: &price{ListPrice: floatPointer(169), MSRP: floatPointer(515)},
					},
					Conditions: &conditions{EndDate: stringPointer("2027-01-07T09:59:59Z")},
				}},
			}},
		}},
	}
	output, err := renderHTML(classified, 1)
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Count(output, `class="sort-button"`); got != 8 {
		t.Errorf("sort button count = %d, want 8", got)
	}
	for _, expected := range []string{
		"A &lt; B",
		`data-sort-type="number" data-sort-value="67"`,
		`data-sort-type="number" data-sort-value="169"`,
		`new Intl.Collator("ja"`,
	} {
		if !strings.Contains(output, expected) {
			t.Errorf("HTML missing %q", expected)
		}
	}
}

func TestFormatsYenWithThousandsSeparators(t *testing.T) {
	if got, want := formatYen(1234567.9), "¥1,234,567"; got != want {
		t.Errorf("formatYen() = %q, want %q", got, want)
	}
}

func floatPointer(value float64) *float64 { return &value }

func stringPointer(value string) *string { return &value }
