# Copilot Instructions

## Project overview

This repository is a Rust CLI that displays Japanese Xbox Store sales for original Xbox and Xbox 360 backward-compatible games.

- `src/main.rs` defines the `--html-output` CLI option.
- `src/lib.rs` fetches SIGL and Xbox backward-compatibility IDs, requests Display Catalog product data, classifies generations, filters sales, and renders console/HTML output.
- `Cargo.toml` and `Cargo.lock` manage dependencies.

## Build, run, test, and lint

Run from the repository root:

```bash
cargo run --locked
cargo run --locked -- --html-output site/index.html
cargo fmt --all -- --check
cargo test --locked
cargo clippy --locked --all-targets -- -D warnings
```

## Architecture and behavior

- Fetch all three IDs in `SIGL_IDS` and the `xbox360` / `xboxOG` arrays from Xbox's backward-compatibility page.
- Merge and deduplicate product IDs, then request the Display Catalog API in batches of at most 50.
- Use typed Serde models for API responses. Optional fields represent incomplete upstream data; propagate request and deserialization errors with context.
- Classify original Xbox before Xbox 360. Use the official generation lists and retain `Xbox360BackwardCompatibil` package-family detection as a fallback.
- A title is on sale only when a Purchase availability has `ListPrice < MSRP`. Render only sale titles.
- Preserve the sortable HTML headers, Japanese locale, JST update time, and Xbox Store product links.
- All HTTP requests use a 15-second timeout.
- The repository uses SHA-256 Git object IDs; GitHub Actions download source archives rather than using `actions/checkout`.
- The Dependabot auto-merge workflow only enables squash auto-merge for patch/minor updates after the required `Pull request checks / tests` check succeeds. Workflows using `pull_request_target` must not check out or execute PR code.

## Code conventions

- Keep API URLs assembled with `concat!` string fragments.
- Keep user-facing output in Japanese.
- Surface errors; avoid broad catches and success-shaped fallbacks.
