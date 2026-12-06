"""Optional command-line runner for the research pipeline (no web server needed).

Usage:   python main.py
It runs the same pipeline the dashboard's "Run Analysis" button uses and prints
the cleaning summary and main results.
"""
from analysis.pipeline import PipelineError, run_pipeline


def main():
    try:
        summary = run_pipeline()
    except PipelineError as exc:
        print(f"Pipeline stopped: {exc}")
        return 1
    print(f"Dataset: {summary['meta']['dataset_file']} ({summary['meta']['dataset_file_bytes']:,} bytes)")
    print("\nRow flow:")
    for stage, rows in summary["row_flow"]:
        print(f"  {stage}: {rows:,}")
    for name, g in summary["stats"]["groups"].items():
        print(f"\n{g['label']}: n={g['deviation_mhz']['n']:,}, mean dev={g['deviation_mhz']['mean']:+.2f} mHz, "
              f"std={g['deviation_mhz']['std']:.2f} mHz, mean 1-min volatility={g['volatility_1min']['mean']:.2f} mHz")
    corr = summary["stats"]["correlation"]["overall"]
    print(f"\nCorrelation (10-min windows): n={corr['n']}, Pearson={corr['pearson']}, Spearman={corr['spearman']}")
    print(f"\nProcessing time: {summary['timings']['total_s']} s")
    print("Outputs written to data/cleaned, outputs/static, outputs/animations and outputs/tables.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
