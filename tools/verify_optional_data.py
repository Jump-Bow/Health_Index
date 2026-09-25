"""Fetch public optional test fixtures and record their byte-level provenance.

Run explicitly from the repository root. No dependency installation, synthetic
replacement data, or production settings are involved. Each network payload is
bounded; ZIP members are validated before extraction into the dataset directory.
UCI raw files are published individually only after the whole archive passes CRC
validation in a same-volume staging directory. Existing adapter caches are not
owned by this downloader: acquisition refuses to replace their source files.
Reruns restart downloads; they do not resume bytes or run alongside adapters.
"""

from __future__ import annotations

import hashlib
import json
import argparse
import ast
import importlib.metadata
import os
import shutil
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlunsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "data" / "engineering_review"
MAX_DOWNLOAD = 64 * 1024 * 1024
SOURCES = {
    "ccpp": {
        "page": "https://archive.ics.uci.edu/dataset/294/combined+cycle+power+plant",
        "download": "https://archive.ics.uci.edu/static/public/294/combined+cycle+power+plant.zip",
        "doi": "10.24432/C5002N",
        "citation": "Tufekci, P. & Kaya, H. (2014). Combined Cycle Power Plant. UCI Machine Learning Repository.",
        "license": "CC BY 4.0",
        "expected": ["CCPP/Folds5x2_pp.xlsx"],
    },
    "steel": {
        "page": "https://archive.ics.uci.edu/dataset/851/steel+industry+energy+consumption",
        "download": "https://archive.ics.uci.edu/static/public/851/steel+industry+energy+consumption.zip",
        "doi": "10.24432/C52G8C",
        "citation": "V E, S., Shin, C. & Cho, Y. (2021). Steel Industry Energy Consumption. UCI Machine Learning Repository.",
        "license": "CC BY 4.0",
        "expected": ["Steel_industry_data.csv"],
    },
    "uci_gas_drift": {
        "page": "https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset",
        "download": "https://archive.ics.uci.edu/static/public/224/gas+sensor+array+drift+dataset.zip",
        "doi": "10.24432/C5RP6W",
        "citation": "Vergara, A. (2012). Gas Sensor Array Drift Dataset. UCI Machine Learning Repository.",
        "license": "CC BY 4.0 footer; legacy description also restricts use to research and excludes commercial use. This acquisition is for local research validation only; commercial licensing remains unresolved.",
        "expected": [f"Dataset/batch{i}.dat" for i in range(1, 11)],
    },
}
_DERIVED_CACHES = {
    "CCPP/Folds5x2_pp.xlsx": "ccpp.csv",
    "Steel_industry_data.csv": "steel.csv",
    "100_Batches_IndPenSim_V3.csv": "process_only.csv",
}


def digest(path: Path) -> dict:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            sha.update(chunk)
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha.hexdigest(),
    }


def download(url: str, destination: Path) -> dict:
    """Publish a complete declared response; callers still validate CRC/source hash.

    Without Content-Length, EOF alone cannot prove source completeness. The
    returned SHA-256 records received bytes, not an authoritative source match.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    request = Request(url, headers={"User-Agent": "HealthIndex-public-data-audit/1.0"})
    with urlopen(request, timeout=60) as response, partial.open("wb") as output:
        if response.status != 200:
            raise ValueError(f"Unexpected HTTP status {response.status} for non-Range download")
        length_header = response.headers.get("Content-Length")
        declared_length = int(length_header) if length_header is not None else None
        if declared_length is not None and declared_length < 0:
            raise ValueError("Invalid negative Content-Length")
        if declared_length is not None and declared_length > MAX_DOWNLOAD:
            raise ValueError(f"Download exceeds {MAX_DOWNLOAD} byte bound: {url}")
        total = 0
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                raise ValueError(f"Download exceeded {MAX_DOWNLOAD} byte bound: {url}")
            output.write(chunk)
        if declared_length is not None and total != declared_length:
            raise ValueError(f"Content-Length mismatch: expected {declared_length} bytes, received {total}")
        parts = urlsplit(response.url)
        resolved_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    partial.replace(destination)
    return {"url": url, "resolved_url": resolved_url, **digest(destination)}


def _guard_derived_caches(destination: Path, expected: list[str]) -> None:
    """Never delete or silently retain a possibly stale, user-owned adapter cache."""
    for source in expected:
        cache_name = _DERIVED_CACHES.get(source)
        if cache_name and (destination / cache_name).exists():
            raise FileExistsError(
                f"Unverified derived cache {destination / cache_name}; acquisition stopped "
                "without changing raw/cache files. Verify its provenance and move it "
                "aside explicitly before replacing its source; this tool does not own it."
            )


def extract(archive: Path, destination: Path, expected: list[str]) -> list[dict]:
    _guard_derived_caches(destination, expected)
    destination.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as bundle:
        member_names = bundle.namelist()
        names = set(member_names)
        if len(names) != len(member_names):
            raise ValueError("Duplicate ZIP member names are ambiguous")
        if not set(expected) <= names:
            raise ValueError(f"Expected files missing in {archive}: {set(expected) - names}")
        selected = [member for member in bundle.infolist() if not member.is_dir()]
        if sum(member.file_size for member in selected) > MAX_DOWNLOAD * 4:
            raise ValueError("Uncompressed payload exceeds extraction bound")
        target_paths = set()
        for member in selected:
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError(f"Unsafe archive path: {member.filename}")
            if ((member.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError(f"Symlink is not a dataset file: {member.filename}")
            target_key = os.path.normcase(str(target))
            if target_key in target_paths:
                raise ValueError(f"Duplicate ZIP target path: {member.filename}")
            target_paths.add(target_key)
        # A mid-extraction failure (including a late CRC error) must not publish
        # any raw member. ZipFile.extract reads each member to EOF and checks CRC.
        with TemporaryDirectory(prefix=f".{destination.name}-staging-", dir=destination.parent) as temp:
            staging = Path(temp)
            if staging.resolve().parent != destination.parent.resolve():
                raise ValueError("Staging directory is outside the destination volume")
            for member in selected:
                bundle.extract(member, staging)
                if (staging / member.filename).stat().st_size != member.file_size:
                    raise ValueError(f"Incomplete extracted member: {member.filename}")
            _guard_derived_caches(destination, expected)
            for name in expected:
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                (staging / name).replace(target)
    return [digest(destination / name) for name in expected]


def indpensim() -> None:
    """Acquire the complete official archive, not a sampled fixture.

    Its 2.57 GB CSV compresses to about 695 MB. Four bounded Range streams keep
    acquisition practical; every Content-Range and official CSV hash is checked.
    Unverified files retain .part suffixes and cannot satisfy the adapter gate.
    """
    source_url = "https://data.mendeley.com/datasets/npt257bjxn/1"
    destination = ROOT / "data" / "indpensim"
    _guard_derived_caches(destination, ["100_Batches_IndPenSim_V3.csv"])
    files_url = "https://data.mendeley.com/public-api/datasets/npt257bjxn/files?folder_id=root&version=1&$start=0&$limit=1000"
    zip_url = "https://data.mendeley.com/public-api/zip/npt257bjxn/download/1"
    metadata_path = EVIDENCE / "sources" / "indpensim-files.json"
    page = download(source_url, EVIDENCE / "sources" / "indpensim.html")
    download(files_url, metadata_path)
    files = json.loads(metadata_path.read_text(encoding="utf-8"))
    expected = {item["filename"]: item["content_details"] for item in files}
    if set(expected) != {"100_Batches_IndPenSim_V3.csv", "100_Batches_IndPenSim_V3_Statistics.csv"}:
        raise ValueError("Official dataset file inventory changed; inspect before acquisition")
    headers = {"User-Agent": "HealthIndex-public-data-audit/1.0"}
    with urlopen(Request(zip_url, method="HEAD", headers=headers), timeout=60) as response:
        archive_size = int(response.headers["Content-Length"])
    if archive_size > 1024**3:
        raise ValueError("Official archive exceeds the 1 GiB acquisition bound")
    required = sum(item["size"] for item in expected.values()) + 2 * archive_size + 512 * 1024**2
    free = shutil.disk_usage(ROOT).free
    if free < required:
        raise ValueError(f"Insufficient free disk: {free} < {required}")
    directory = EVIDENCE / "downloads"
    directory.mkdir(parents=True, exist_ok=True)
    chunk_size = 32 * 1024**2
    start_time = time.perf_counter()

    def get_chunk(start: int) -> Path:
        end = min(start + chunk_size, archive_size) - 1
        target = directory / f"indpensim.zip.part{start // chunk_size:03d}"
        request = Request(zip_url, headers={**headers, "Range": f"bytes={start}-{end}"})
        with urlopen(request, timeout=90) as response, target.open("wb") as output:
            expected_range = f"bytes {start}-{end}/{archive_size}"
            if response.status != 206 or response.headers.get("Content-Range") != expected_range:
                raise ValueError(f"Server did not honor requested range {expected_range}")
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > end - start + 1:
                    raise ValueError("Range response exceeded expected length")
                output.write(chunk)
        if target.stat().st_size != end - start + 1:
            raise ValueError("Incomplete archive range")
        print(f"IndPenSim archive range {start}-{end} complete", flush=True)
        return target

    starts = list(range(0, archive_size, chunk_size))
    pieces = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(get_chunk, start): start for start in starts}
        for future in as_completed(pending):
            pieces[pending[future]] = future.result()
    archive = directory / "indpensim.zip"
    staged_archive = archive.with_suffix(".zip.part")
    with staged_archive.open("wb") as output:
        for start in starts:
            with pieces[start].open("rb") as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    if staged_archive.stat().st_size != archive_size:
        raise ValueError("Assembled archive has wrong length")
    staged_archive.replace(archive)
    destination.mkdir(parents=True, exist_ok=True)
    extracted = []
    with ZipFile(archive) as bundle:
        members = {Path(member.filename).name: member for member in bundle.infolist() if not member.is_dir()}
        if set(members) != set(expected):
            raise ValueError(f"Unexpected archive members: {list(members)}")
        for filename, details in expected.items():
            member = members[filename]
            if member.file_size != details["size"]:
                raise ValueError(f"Official size mismatch: {filename}")
            staged = destination / f"{filename}.part"
            with bundle.open(member) as source, staged.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            if digest(staged)["sha256"] != details["sha256_hash"]:
                raise ValueError(f"Official SHA-256 mismatch: {filename}")
            _guard_derived_caches(destination, [filename])
            target = destination / filename
            staged.replace(target)
            extracted.append(digest(target))
            print(f"{filename}: official SHA-256 verified", flush=True)
    report = {
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "page": source_url,
        "page_evidence": page,
        "files_api": files_url,
        "doi": "10.17632/npt257bjxn.1",
        "citation": "Goldrick, S. et al. (2019). Data for: Modern day monitoring and control challenges outlined on an industrial-scale benchmark fermentation process. Mendeley Data, V1.",
        "license": "CC BY 4.0",
        "nature": "Official mathematical simulation benchmark; not private real-production data.",
        "archive": {"url": zip_url, **digest(archive)},
        "files": extracted,
        "elapsed_seconds": time.perf_counter() - start_time,
        "disk_free_before_bytes": free,
    }
    (EVIDENCE / "indpensim_provenance.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for part in pieces.values():
        if part.resolve().parent != directory.resolve():
            raise ValueError("Unexpected temporary chunk location")
        part.unlink()


def audit() -> None:
    """Summarize saved pytest JUnit evidence without changing tests or assertions."""
    def cases(path: Path) -> dict:
        root = ET.parse(path).getroot()
        suite = root.find("testsuite")
        results = []
        for case in root.iter("testcase"):
            classname = case.get("classname", "")
            name = case.get("name", "")
            test_id = (
                f"{classname.replace('.', '/')}.py::{name}"
                if classname else f"{name.replace('.', '/')}.py"
            )
            state = next((key for key in ("failure", "error", "skipped") if case.find(key) is not None), "passed")
            node = case.find(state)
            results.append({
                "test_id": test_id,
                "outcome": state,
                "reason": node.get("message", "") if node is not None else None,
                "detail": node.text if node is not None else None,
                "seconds": float(case.get("time", "0")),
            })
        return {"junit": path.relative_to(ROOT).as_posix(), "summary": dict(suite.attrib), "cases": results}

    before = cases(EVIDENCE / "skip_before.xml")
    runs = [cases(path) for path in (
        EVIDENCE / "skip_before.xml",
        EVIDENCE / "skip_after_uci.xml",
        EVIDENCE / "skip_after_all.xml",
    ) if path.exists()]
    initial_skips = []
    for item in before["cases"]:
        if item["outcome"] != "skipped":
            continue
        expanded = [item["test_id"]]
        if "::" not in item["test_id"]:
            tree = ast.parse((ROOT / item["test_id"]).read_text(encoding="utf-8"))
            expanded = [f"{item['test_id']}::{node.name}" for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
        initial_skips.append({**item, "expanded_test_ids": expanded})
    latest = {item["test_id"]: item for item in runs[-1]["cases"]}
    remaining = []
    for item in initial_skips:
        for test_id in item["expanded_test_ids"]:
            result = latest.get(test_id)
            if result is None or result["outcome"] != "passed":
                remaining.append({"test_id": test_id, "outcome": result["outcome"] if result else "not_collected", "reason": result["reason"] if result else item["detail"]})
    provenance = json.loads((EVIDENCE / "public_data_provenance.json").read_text(encoding="utf-8"))["datasets"]
    indpensim_report = EVIDENCE / "indpensim_provenance.json"
    if indpensim_report.exists():
        provenance["indpensim"] = json.loads(indpensim_report.read_text(encoding="utf-8"))
    skip_sites = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines, 1):
            if any(token in line for token in ("pytest.skip(", "pytest.mark.skipif(", "pytest.importorskip(")):
                skip_sites.append({"path": path.relative_to(ROOT).as_posix(), "line": index, "source": line.strip()})
    caches = [ROOT / path for path in ("data/ccpp/ccpp.csv", "data/steel/steel.csv", "data/indpensim/process_only.csv")]
    dependencies = {}
    for name in ("fastapi", "httpx", "dash", "plotly", "openpyxl"):
        try:
            dependencies[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            dependencies[name] = None
    verified_paths = [ROOT / path for path in (
        "tests/test_ccpp.py", "tests/test_steel.py", "tests/test_indpensim.py",
        "tests/test_uci_gas_drift.py", "tests/test_p2_fwer_split.py",
        "src/health_index/adapters/ccpp.py", "src/health_index/adapters/steel.py",
        "src/health_index/adapters/indpensim.py", "src/health_index/adapters/uci_gas_drift.py",
    )]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "Independent audit of the prior 13 skips; no synthetic substitute and no weakened assertion.",
        "initial_pytest_skip_records": len(initial_skips),
        "initial_unexecuted_test_functions": sum(len(item["expanded_test_ids"]) for item in initial_skips),
        "initial_skips": initial_skips,
        "static_skip_sites": skip_sites,
        "runs": runs,
        "datasets": provenance,
        "adapter_generated_caches": [digest(path) for path in caches if path.exists()],
        "existing_tep": [digest(path) for path in sorted((ROOT / "data" / "tep").glob("*.mat"))],
        "installed_optional_dependencies": dependencies,
        "verified_source_files": [digest(path) for path in verified_paths],
        "remaining_test_blockers": remaining,
        "limitations": [
            "Gas UCI footer states CC BY 4.0, while its legacy description excludes commercial use; this run is local research validation and is not commercial-license clearance.",
            "IndPenSim is an official mathematical simulation benchmark, not private real-production observations.",
            "Public benchmark success does not establish private-process thresholds, industrial detection power, or operational readiness.",
            "Original 13 skips include two collection-level module skips hiding 16 test functions; compare expanded node IDs, not only the headline skip count.",
            "Setting PYTHONUTF8=1 is incompatible with this Python 3.10 environment's legacy-encoded .pth; tests use its existing locale with PYTHONIOENCODING=utf-8 only.",
        ],
        "steel_failure_evidence": "data/engineering_review/steel_timestamp_evidence.json",
        "commands": {
            "uci_download": ".venv/Scripts/python.exe tools/verify_optional_data.py",
            "indpensim_download": ".venv/Scripts/python.exe tools/verify_optional_data.py --indpensim",
            "targeted_pytest": ".venv/Scripts/python.exe -m pytest tests/test_ccpp.py tests/test_steel.py tests/test_indpensim.py tests/test_uci_gas_drift.py tests/test_p2_fwer_split.py -q -rs --junitxml=data/engineering_review/skip_after_all.xml",
            "summary": ".venv/Scripts/python.exe tools/verify_optional_data.py --audit",
        },
    }
    (EVIDENCE / "skip_audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Audited {len(initial_skips)} initial skip records; {len(remaining)} test functions remain blocked or failing")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--indpensim", action="store_true", help="Fetch the complete 695 MB official IndPenSim ZIP and verify the 2.57 GB CSV")
    parser.add_argument("--audit", action="store_true", help="Summarize saved JUnit and source provenance into skip_audit.json")
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    if args.audit:
        audit()
        return
    if args.indpensim:
        indpensim()
        return
    report = {"retrieved_at": datetime.now(timezone.utc).isoformat(), "datasets": {}}
    for name, source in SOURCES.items():
        _guard_derived_caches(ROOT / "data" / name, source["expected"])
    for name, source in SOURCES.items():
        page = download(source["page"], EVIDENCE / "sources" / f"{name}.html")
        archive_path = EVIDENCE / "downloads" / f"{name}.zip"
        archive = download(source["download"], archive_path)
        files = extract(archive_path, ROOT / "data" / name, source["expected"])
        report["datasets"][name] = {**source, "page_evidence": page, "archive": archive, "files": files}
        (EVIDENCE / "public_data_provenance.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"{name}: {archive['bytes']} archive bytes; {len(files)} expected files validated", flush=True)


if __name__ == "__main__":
    main()
