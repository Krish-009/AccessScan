"""scripts/benchmark.py: its helpers, and full runs against a fake API (no network)."""

import json
import statistics

import httpx
import pytest

import benchmark
from accessscan.cache import cache_key

LATENCY_S = 0.25  # what every fake request "takes"


class FakeAPI:
    """Just enough of the API: /health, and POST /scans with a same-URL cache."""

    def __init__(self, *, fail=None, status=200, raise_exc=None):
        self.now = 0.0
        self.cached = set()
        self.sent = []
        self.fail = fail or {}  # url -> (status, detail)
        self.health_status = status
        self.raise_exc = raise_exc

    def clock(self):
        return self.now

    def __call__(self, request):
        if request.url.path == "/health":
            return httpx.Response(self.health_status, json={"status": "ok"})
        url = json.loads(request.content)["url"]
        self.sent.append(url)
        self.now += LATENCY_S
        if self.raise_exc is not None:
            raise self.raise_exc
        if url in self.fail:
            status, detail = self.fail[url]
            return httpx.Response(status, json={"detail": detail})
        key = cache_key(url)
        hit = key in self.cached
        self.cached.add(key)
        report = {"duration_ms": 0 if hit else 200, "score": 90, "issues": [{}, {}]}
        return httpx.Response(200, json=report, headers={"X-Cache": "HIT" if hit else "MISS"})

    def client(self):
        return httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(self))


URLS = ["https://a.example/", "https://b.example/page?q=1"]


def test_load_urls_skips_blank_lines_and_comments(tmp_path):
    path = tmp_path / "urls.txt"
    path.write_text("# comment\n\nhttps://a.example/\n  https://b.example/x  \n", encoding="utf-8")
    assert benchmark.load_urls(path) == ["https://a.example/", "https://b.example/x"]


def test_load_urls_refuses_a_list_with_no_urls(tmp_path):
    path = tmp_path / "urls.txt"
    path.write_text("# only a comment\n\n", encoding="utf-8")
    with pytest.raises(benchmark.BenchmarkError, match="no URLs"):
        benchmark.load_urls(path)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://a.example", "https://a.example/?accessscan-bench=n1"),
        ("https://a.example/p?q=1", "https://a.example/p?q=1&accessscan-bench=n1"),
        ("https://a.example/p#top", "https://a.example/p?accessscan-bench=n1"),
    ],
)
def test_bust_adds_a_query_parameter(url, expected):
    assert benchmark.bust(url, "n1") == expected


def test_each_nonce_gives_a_new_cache_key():
    url = "https://a.example/page"
    keys = {
        cache_key(url),
        cache_key(benchmark.bust(url, "1")),
        cache_key(benchmark.bust(url, "2")),
    }
    assert len(keys) == 3


@pytest.mark.parametrize(("p", "expected"), [(0, 1.0), (50, 5.5), (95, 9.55), (100, 10.0)])
def test_percentile_interpolates_between_ranks(p, expected):
    values = [float(v) for v in range(10, 0, -1)]  # unsorted on purpose
    assert benchmark.percentile(values, p) == pytest.approx(expected)


def test_percentile_matches_statistics_inclusive_quantiles():
    values = [812.0, 95.5, 1203.1, 640.0, 640.0, 77.7, 3011.9, 450.2, 980.4, 120.0, 333.3]
    cuts = statistics.quantiles(values, n=100, method="inclusive")
    assert benchmark.percentile(values, 50) == pytest.approx(cuts[49])
    assert benchmark.percentile(values, 95) == pytest.approx(cuts[94])


def test_percentile_of_one_value_is_that_value():
    assert benchmark.percentile([42.0], 95) == 42.0


@pytest.mark.parametrize(("values", "p"), [([], 50), ([1.0], -1), ([1.0], 101)])
def test_percentile_rejects_bad_input(values, p):
    with pytest.raises(ValueError):
        benchmark.percentile(values, p)


def test_run_misses_then_warms_then_hits():
    api = FakeAPI()
    pauses = []
    with api.client() as client:
        samples = benchmark.run(
            client, URLS, rounds=2, clock=api.clock, sleep=pauses.append, run_id="r"
        )

    phases = [s.phase for s in samples]
    assert phases == ["uncached"] * 4 + ["warm"] * 2 + ["cached"] * 4
    uncached = [s for s in samples if s.phase == "uncached"]
    assert {s.cache for s in uncached} == {"MISS"}
    assert len({s.url for s in uncached}) == 4  # every uncached request is a new cache key
    assert [s.url for s in samples if s.phase == "warm"] == URLS
    assert {s.cache for s in samples if s.phase == "cached"} == {"HIT"}
    assert all(s.latency_ms == pytest.approx(LATENCY_S * 1000) for s in samples)
    assert uncached[0] == benchmark.Sample(
        "uncached", "https://a.example/?accessscan-bench=r-0-0", 200, "MISS", 250.0, 200, 90, 2
    )
    # A pause before each of the 6 requests that fetch a page, except the first; none
    # before a cache hit.
    assert pauses == [benchmark.DEFAULT_PAUSE] * 5


def test_run_records_a_refused_url_and_carries_on():
    bad = "https://bad.example/?accessscan-bench=r-0-0"
    api = FakeAPI(fail={bad: (400, "That page is not HTML.")})
    with api.client() as client:
        samples = benchmark.run(
            client, ["https://bad.example/"], rounds=1, sleep=lambda _: None, run_id="r"
        )

    assert samples[0].status == 400
    assert samples[0].error == "That page is not HTML."
    assert samples[0].score is None
    assert len(samples) == 3  # the run went on to the warm-up and the cached phase


def test_run_records_a_request_that_got_no_response():
    api = FakeAPI(raise_exc=httpx.ReadTimeout("timed out"))
    with api.client() as client:
        samples = benchmark.run(client, URLS[:1], rounds=1, sleep=lambda _: None)

    assert {s.status for s in samples} == {None}
    assert samples[0].error == "ReadTimeout: timed out"


def test_run_stops_at_a_429():
    api = FakeAPI(fail={"https://a.example/": (429, "Too many scans. Try again in 30 seconds.")})
    with (
        api.client() as client,
        pytest.raises(benchmark.BenchmarkError, match="SCAN_RATE_LIMIT above 3"),
    ):
        benchmark.run(client, URLS[:1], rounds=1, sleep=lambda _: None)


def sample(phase, latency, *, status=200, cache=None, server_ms=100):
    cache = cache or benchmark.EXPECTED_CACHE.get(phase)
    return benchmark.Sample(phase, "u", status, cache, latency, server_ms, 90, 0)


def test_summarise_leaves_out_failures_and_wrong_cache_headers():
    samples = [
        sample("uncached", 100.0, server_ms=80),
        sample("uncached", 300.0, server_ms=240),
        sample("uncached", 200.0, server_ms=150),
        sample("uncached", 5.0, cache="HIT"),  # served from cache: not an uncached figure
        sample("uncached", 9000.0, status=400),
        sample("warm", 700.0),
        sample("cached", 12.0),
    ]
    summary = benchmark.summarise(samples, "uncached")

    assert (summary.sent, summary.measured, summary.unexpected_cache, summary.failed) == (
        5,
        3,
        1,
        1,
    )
    assert (summary.p50_ms, summary.min_ms, summary.max_ms) == (200.0, 100.0, 300.0)
    assert summary.p95_ms == pytest.approx(290.0)
    assert summary.server_p50_ms == 150.0


def test_summarise_cached_ignores_the_servers_original_scan_time():
    summary = benchmark.summarise([sample("cached", 12.0), sample("cached", 14.0)], "cached")
    assert summary.p50_ms == 13.0
    assert summary.server_p50_ms is None


def test_summarise_with_nothing_measured_has_no_percentiles():
    summary = benchmark.summarise([sample("cached", 12.0, status=500)], "cached")
    assert (summary.measured, summary.failed, summary.p50_ms, summary.p95_ms) == (0, 1, None, None)


def test_markdown_rows_match_the_metrics_table():
    summaries = [
        benchmark.summarise([sample("uncached", 800.0), sample("uncached", 1200.0)], "uncached"),
        benchmark.summarise([sample("cached", 20.0), sample("cached", 30.0)], "cached"),
    ]
    rows = benchmark.markdown_rows(summaries, "2026-12-04", url_count=1, rounds=2).splitlines()

    assert rows == [
        "| 2026-12-04 | 2 | no | 1000 | 1180 | 1 URLs × 2 rounds; API fetch + scan p50 100 / p95 100 ms |",
        "| 2026-12-04 | 2 | yes | 25 | 30 | 1 URLs × 2 rounds |",
    ]


def test_main_writes_raw_results_and_prints_table_rows(tmp_path, capsys):
    urls = tmp_path / "urls.txt"
    urls.write_text("\n".join(URLS), encoding="utf-8")
    out = tmp_path / "results"
    api = FakeAPI()

    code = benchmark.main(
        ["--urls", str(urls), "--rounds", "2", "--out", str(out), "--api", "http://api.test"],
        transport=httpx.MockTransport(api),
        sleep=lambda _: None,
    )

    assert code == 0
    [written] = out.glob("benchmark-*.json")
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["urls"] == URLS
    assert record["rounds"] == 2
    assert len(record["samples"]) == 10
    assert [s["phase"] for s in record["summaries"]] == ["uncached", "cached"]
    assert {"platform", "processor", "cpus", "python"} <= record["machine"].keys()
    printed = capsys.readouterr().out
    assert "| 4 | no |" in printed
    assert "| 4 | yes |" in printed


def test_main_fails_cleanly_when_the_api_is_unhealthy(tmp_path, capsys):
    urls = tmp_path / "urls.txt"
    urls.write_text(URLS[0], encoding="utf-8")

    code = benchmark.main(
        ["--urls", str(urls), "--out", str(tmp_path)],
        transport=httpx.MockTransport(FakeAPI(status=503)),
        sleep=lambda _: None,
    )

    assert code == 1
    assert "health answered 503" in capsys.readouterr().err
    assert not list(tmp_path.glob("benchmark-*.json"))


def test_main_rejects_zero_rounds(tmp_path):
    with pytest.raises(SystemExit):
        benchmark.main(["--rounds", "0", "--out", str(tmp_path)])
