"""WHY: interrupted public-data acquisition must never expose a truncated fixture."""

import hashlib
import os
from pathlib import Path
from zipfile import BadZipFile, ZIP_STORED, ZipFile

import pytest

from tools import verify_optional_data as public_data


@pytest.fixture(autouse=True)
def isolated_root(tmp_path, monkeypatch):
    monkeypatch.setattr(public_data, "ROOT", tmp_path)


def archive(tmp_path, contents):
    path = tmp_path / "public.zip"
    with ZipFile(path, "w", compression=ZIP_STORED) as bundle:
        for name, payload in contents.items():
            bundle.writestr(name, payload)
    return path


def test_interrupted_extraction_preserves_published_raw_then_rerun_succeeds(tmp_path, monkeypatch):
    """A stop in the middle of decompression must leave the old usable input intact."""
    destination = tmp_path / "steel"
    destination.mkdir()
    raw = destination / "Steel_industry_data.csv"
    raw.write_bytes(b"previous complete raw")
    expected = {raw.name: b"new complete raw"}
    zipped = archive(tmp_path, expected)

    def interrupted_extract(self, member, path=None, **kwargs):
        name = member.filename if hasattr(member, "filename") else member
        partial = Path(path) / name
        partial.parent.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(b"truncated")
        raise KeyboardInterrupt("controlled mid-extraction interruption")

    with monkeypatch.context() as patch:
        patch.setattr(ZipFile, "extract", interrupted_extract)
        with pytest.raises(KeyboardInterrupt):
            public_data.extract(zipped, destination, list(expected))
    assert raw.read_bytes() == b"previous complete raw"
    result = public_data.extract(zipped, destination, list(expected))
    assert raw.read_bytes() == expected[raw.name]
    assert result[0]["sha256"] == hashlib.sha256(expected[raw.name]).hexdigest()


def test_late_crc_failure_publishes_none_of_the_archive(tmp_path):
    """Even an earlier valid member must stay unpublished if a later CRC fails."""
    payloads = {"batch1.dat": b"new good batch", "batch2.dat": b"unique CRC payload"}
    zipped = archive(tmp_path, payloads)
    zipped.write_bytes(zipped.read_bytes().replace(b"unique CRC payload", b"broken CRC payload", 1))
    destination = tmp_path / "gas"
    destination.mkdir()
    for name in payloads:
        (destination / name).write_bytes(b"previous complete raw")
    with pytest.raises(BadZipFile):
        public_data.extract(zipped, destination, list(payloads))
    assert all((destination / name).read_bytes() == b"previous complete raw" for name in payloads)


@pytest.mark.parametrize("source, cache", [
    ("Steel_industry_data.csv", "steel.csv"),
    ("CCPP/Folds5x2_pp.xlsx", "ccpp.csv"),
])
def test_unverified_adapter_cache_blocks_raw_replacement_without_deletion(tmp_path, source, cache):
    """A successful redownload must not silently leave a stale or user-owned cache active."""
    destination = tmp_path / "dataset"
    raw = destination / source
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"previous complete raw")
    cached = destination / cache
    cached.write_bytes(b"unknown user or partial adapter cache")
    zipped = archive(tmp_path, {source: b"new complete raw"})
    with pytest.raises(FileExistsError, match=cache):
        public_data.extract(zipped, destination, [source])
    assert cached.read_bytes() == b"unknown user or partial adapter cache"
    assert raw.read_bytes() == b"previous complete raw"


def test_publication_interruption_leaves_only_complete_files_and_rerun_converges(tmp_path, monkeypatch):
    """Atomicity is per raw file; a restart must safely complete a partially published set."""
    payloads = {"batch1.dat": b"new complete first", "batch2.dat": b"new complete second"}
    zipped = archive(tmp_path, payloads)
    destination = tmp_path / "gas"
    destination.mkdir()
    for name in payloads:
        (destination / name).write_bytes(b"previous complete raw")
    original_replace = Path.replace

    def interrupted_replace(self, target):
        if Path(target) == destination / "batch2.dat":
            raise KeyboardInterrupt("controlled between-file publication interruption")
        return original_replace(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupted_replace)
        with pytest.raises(KeyboardInterrupt):
            public_data.extract(zipped, destination, list(payloads))
    for name, payload in payloads.items():
        assert (destination / name).read_bytes() in (b"previous complete raw", payload)
    public_data.extract(zipped, destination, list(payloads))
    assert all((destination / name).read_bytes() == payload for name, payload in payloads.items())


def test_digest_detects_tail_corruption_beyond_first_megabyte(tmp_path):
    """A prefix-only digest would certify a truncated or tail-corrupted download."""
    raw = tmp_path / "large.csv"
    prefix = b"0123456789" * 110000
    raw.write_bytes(prefix + b"A")
    original = public_data.digest(raw)
    raw.write_bytes(prefix + b"B")
    changed = public_data.digest(raw)
    assert original["bytes"] == changed["bytes"] == len(prefix) + 1
    assert original["sha256"] != changed["sha256"]


def test_unsafe_member_rejected_before_any_publication(tmp_path):
    zipped = archive(tmp_path, {"batch1.dat": b"good", "../outside.dat": b"bad"})
    destination = tmp_path / "gas"
    with pytest.raises(ValueError, match="Unsafe archive path"):
        public_data.extract(zipped, destination, ["batch1.dat"])
    assert not (destination / "batch1.dat").exists()
    assert not (tmp_path / "outside.dat").exists()


def test_interrupted_network_read_preserves_download_then_rerun_succeeds(tmp_path, monkeypatch):
    """A read failure must leave the complete prior archive, never its .part payload."""
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous complete archive")

    class Response:
        headers = {}
        status = 200
        url = "https://example.invalid/official.zip"

        def __init__(self, chunks):
            self.chunks = iter(chunks)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            chunk = next(self.chunks)
            if isinstance(chunk, Exception):
                raise chunk
            return chunk

    interrupted = Response([b"partial", TimeoutError("controlled network failure")])
    monkeypatch.setattr(public_data, "urlopen", lambda *args, **kwargs: interrupted)
    with pytest.raises(TimeoutError):
        public_data.download(Response.url, target)
    assert target.read_bytes() == b"previous complete archive"
    complete = Response([b"new complete archive", b""])
    monkeypatch.setattr(public_data, "urlopen", lambda *args, **kwargs: complete)
    public_data.download(Response.url, target)
    assert target.read_bytes() == b"new complete archive"


def test_indpensim_unverified_cache_blocks_before_network(tmp_path, monkeypatch):
    """A hash-verified raw file alone cannot certify a pre-existing process-only cache."""
    cache = tmp_path / "data" / "indpensim" / "process_only.csv"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"unknown cache ownership")

    def unexpected_network(*args, **kwargs):
        pytest.fail("IndPenSim acquisition should stop before network when cache is unverified")

    monkeypatch.setattr(public_data, "urlopen", unexpected_network)
    with pytest.raises(FileExistsError, match="process_only.csv"):
        public_data.indpensim()
    assert cache.read_bytes() == b"unknown cache ownership"


@pytest.mark.parametrize("status, declared_length, reason", [
    (200, "20", "Content-Length"),
    (206, "5", "HTTP status"),
])
def test_short_clean_eof_or_unrequested_partial_response_never_replaces_archive(
    tmp_path, monkeypatch, status, declared_length, reason
):
    """A server's clean EOF is not proof that its declared full response arrived."""
    target = tmp_path / "dataset.zip"
    target.write_bytes(b"previous complete archive")

    class Response:
        headers = {"Content-Length": declared_length}
        url = "https://example.invalid/official.zip"

        def __init__(self):
            self.status = status
            self.chunks = iter([b"short", b""])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            return next(self.chunks)

    monkeypatch.setattr(public_data, "urlopen", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match=reason):
        public_data.download(Response.url, target)
    assert target.read_bytes() == b"previous complete archive"


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive target-path collision")
def test_windows_case_colliding_members_rejected_before_raw_replacement(tmp_path):
    """Distinct ZIP strings cannot be allowed to overwrite one Windows target."""
    expected = "Steel_industry_data.csv"
    zipped = archive(tmp_path, {expected: b"expected", expected.lower(): b"not-good"})
    destination = tmp_path / "steel"
    destination.mkdir()
    raw = destination / expected
    raw.write_bytes(b"previous complete raw")
    with pytest.raises(ValueError, match="target path"):
        public_data.extract(zipped, destination, [expected])
    assert raw.read_bytes() == b"previous complete raw"
