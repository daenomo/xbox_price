# Copilot Instructions

## Project overview

This repository is a Go CLI that displays Japanese Xbox Store sales for original Xbox and Xbox 360 backward-compatible games.

- `main.go` defines the CLI and implements HTTP collection, generation classification, sale filtering, and console/HTML output.
- `main_test.go` covers parsing, deduplication, classification, sale detection, and HTML rendering.
- `go.mod` declares the Go version and module path. The app uses only the standard library.

## Build, run, test, and lint

Use mise to install the pinned Go toolchain, then run from the repository root:

```bash
mise install
mise exec -- go run .
mise exec -- go run . --html-output site/index.html
mise exec -- gofmt -w .
mise exec -- go test ./...
mise exec -- go vet ./...
```

## Architecture and behavior

- Fetch all three IDs in `siglIDs` and the `xbox360` / `xboxOG` arrays from Xbox's backward-compatibility page.
- Merge and deduplicate product IDs, then request the Display Catalog API in batches of at most 50.
- Use typed JSON models for API responses. Optional fields represent incomplete upstream data; propagate request and deserialization errors with context.
- Classify original Xbox before Xbox 360. Use the official generation lists and retain `Xbox360BackwardCompatibil` package-family detection as a fallback.
- A title is on sale only when a Purchase availability has `ListPrice < MSRP`. Render only sale titles.
- Preserve the sortable HTML headers, Japanese locale, JST update time, and Xbox Store product links.
- All HTTP requests use a 15-second timeout.
- The repository uses SHA-256 Git object IDs; GitHub Actions download source archives rather than using `actions/checkout`.
- The Dependabot auto-merge workflow only enables squash auto-merge for patch/minor updates after the required `Pull request checks / tests` check succeeds. Workflows using `pull_request_target` must not check out or execute PR code.

## Code conventions

- Keep HTTP timeouts and error context on all API calls.
- Keep user-facing output in Japanese.
- Surface errors; avoid broad catches and success-shaped fallbacks.
