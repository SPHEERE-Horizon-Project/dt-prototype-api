"""Validate asset-characterisation spreadsheets and export standalone inputs."""
import argparse
import json
from pathlib import Path
from .characterisation import run_characterisation


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs",type=Path,required=True,help="Asset characterisation XLSX workbook")
    parser.add_argument("--quantities",type=Path,help="Optional resolved_asset_quantities.csv with matching exact identities/units")
    parser.add_argument("--output",type=Path,required=True,help="New output directory")
    parser.add_argument("--calculate",action="store_true",help="Also call unchanged standalone calculators for complete inputs")
    args=parser.parse_args(argv)
    out=run_characterisation(args.inputs,args.output,args.quantities,calculate=args.calculate)
    manifest=json.loads((out/"manifest.json").read_text())
    print(f"Asset characterisation {manifest['status']}: {out}")
    if manifest["status"]!="complete":raise SystemExit(2)


if __name__=="__main__":main()
