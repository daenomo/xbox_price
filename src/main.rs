use clap::Parser;
use std::path::PathBuf;

#[derive(Debug, Parser)]
#[command(name = "xbox-price", version, about = "Xbox legacy game sale listings")]
struct Args {
    #[arg(long, value_name = "PATH")]
    html_output: Option<PathBuf>,
}

fn main() -> anyhow::Result<()> {
    xbox_price::run(Args::parse().html_output)
}
