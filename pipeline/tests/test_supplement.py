from dataclasses import dataclass, field
from html import escape
import shutil

import pytest
import requests

from pipeline import supplement
from pipeline.captures import read_capture


@dataclass
class Response:
    content: bytes
    status_code: int = 200
    headers: dict = field(default_factory=dict)

    @property
    def is_redirect(self):
        return bool(self.headers.get("Location"))

    def raise_for_status(self):
        assert self.status_code < 400


class Session:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []

    def get(self, url, *, allow_redirects, **kwargs):
        assert not allow_redirects
        self.requests.append(url)
        response = self.responses[url]
        if isinstance(response, Exception):
            raise response
        return response


ROOT = supplement.ROOT
ARCHIVE = supplement.ARCHIVE
SERIES = supplement.SERIES
NBS = "https://www.stats.gov.cn"
MOF = "https://gks.mof.gov.cn"
PBC = "https://www.pbc.gov.cn"


def article(url, title):
    title = escape(title)
    return f'<a href="{escape(url)}" title="{title}">{title}</a>'


def listing(*links):
    return Response(("<html>" + "".join(links) + "</html>").encode())


@pytest.fixture
def release_responses():
    releases = [
        (f"{NBS}/sj/zxfb/202701/t20270115_9999991.html",
         "2026年12月份70个大中城市商品住宅销售价格变动情况",
         "housing/2026-11.html", "2026年11月份70个", "2026年12月份70个"),
        (f"{NBS}/sj/zxfb/202701/t20270119_9999992.html",
         "2026年居民收入和消费支出情况",
         "households/2025-q4.html", "2025年居民收入和消费支出情况", "2026年居民收入和消费支出情况"),
        (f"{MOF}/tongjishuju/202701/t20270128_9999993.htm",
         "2026年财政收支情况",
         "fiscal/2026-11.html", "2026年1-11月财政收支情况", "2026年财政收支情况"),
        (f"{PBC}/goutongjiaoliu/113456/113469/2027012810123456789/index.html",
         "2026年四季度金融机构贷款投向统计报告",
         "loans/2026-09.html", "2026年三季度", "2026年四季度"),
        (f"{NBS}/sj/zxfb/202703/t20270315_9999994.html",
         "2027年1—2月份社会消费品零售总额增长2.8%",
         "retail-combined/2026-03-16_jan-feb.html", "2026年1—2月份", "2027年1—2月份"),
    ]
    links = [article(url, title) for url, title, *_ in releases]
    # The aggregate republishes the same official NBS release under a second URL.
    mirror_link = links[1].replace("/sj/zxfb/", "/sj/zxfbhjd/")
    responses = {
        f"{NBS}/sj/zxfb/": listing(links[0], links[1], links[4]),
        f"{NBS}/sj/zxfb/index_1.html": listing(links[0], links[1]),
        f"{NBS}/sj/zxfbhjd/": listing(mirror_link),
        f"{MOF}/tongjishuju/": listing(links[2]),
        f"{PBC}/goutongjiaoliu/113456/113469/index.html": listing(links[3]),
        f"{PBC}/goutongjiaoliu/113456/113469/11040-2.html": listing(links[3]),
    }
    for url, title, file, before, after in releases:
        raw = (ROOT / ARCHIVE / file).read_bytes().replace(before.encode(), after.encode())
        responses[url] = Response(raw)
    return responses


@pytest.fixture
def repo(tmp_path):
    for path in (SERIES, supplement.PANEL.parent):
        shutil.copytree(ROOT / path, tmp_path / path)
    for group in supplement.GROUP_SERIES:
        shutil.copytree(ROOT / ARCHIVE / group, tmp_path / ARCHIVE / group)
    return tmp_path


def observations(root, series):
    return supplement.read(root / SERIES / f"{series}.json")["observations"]


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_verify_apply_and_skip_covered_periods(repo, release_responses):
    before = snapshot(repo)
    verified = supplement.refresh(repo, Session(release_responses), apply=False)
    assert len(verified) == 5
    assert snapshot(repo) == before

    assert supplement.refresh(repo, Session(release_responses)) == verified
    assert supplement.read(repo / supplement.PANEL)["periods"][-1] == "2026-12"
    assert observations(repo, "nbs-income-disposable")[-1]["src"] == "rel:20270119"
    assert observations(repo, "mof-land-transfer-revenue")[-1]["period"] == "2026-12"
    assert observations(repo, "pbc-mortgage-balance")[-1]["src"] == "rel:20270128"
    retail = observations(repo, "nbs-retail-total")[-1]
    assert (retail["period"], retail["span"], retail["src"]) == ("2027-02", 2, "rel:20270315")
    assert (repo / ARCHIVE / "retail-combined/2027-03-15_jan-feb.html").exists()

    updated = snapshot(repo)
    session = Session(release_responses)
    assert supplement.refresh(repo, session) == []
    assert len(session.requests) == sum(len(source.listings) for source in supplement.SOURCES)
    assert snapshot(repo) == updated


def test_invalid_release_leaves_all_groups_unchanged(repo, release_responses):
    url = next(url for url in release_responses if "2027012810123456789" in url)
    invalid = "<h1>2026年四季度金融机构贷款投向统计报告</h1>2026年四季度末"
    release_responses[url] = Response(invalid.encode())
    before = snapshot(repo)

    with pytest.raises(ValueError):
        supplement.refresh(repo, Session(release_responses))

    after = snapshot(repo)
    added = set(after) - set(before)
    assert added and all(str(path).startswith("data/archive/captures/") for path in added)
    assert all(after[path] == body for path, body in before.items())
    records = list((repo / ARCHIVE / "captures/records").glob("*.json"))
    bodies = [read_capture(repo / ARCHIVE, f"records/{record.name}") for record in records]
    assert invalid.encode() in bodies


def test_reject_redirect_before_contacting_foreign_origin(release_responses):
    url = f"{NBS}/sj/zxfb/"
    release_responses[url] = Response(b"", 302, {"Location": "https://www.stats.gov.cn.example/sj/zxfb/"})
    session = Session(release_responses)

    with pytest.raises(ValueError, match="unexpected official URL"):
        supplement.discover(session, {})

    assert session.requests == [url]


def test_unofficial_links_never_become_candidates(release_responses):
    url = f"{PBC}/goutongjiaoliu/113456/113469/index.html"
    forbidden = "https://other.example/goutongjiaoliu/113456/113469/2028012810123456789/index.html"
    raw = release_responses[url].content.decode().replace(
        "</html>", article(forbidden, "2027年四季度金融机构贷款投向统计报告") + "</html>"
    )
    release_responses[url] = Response(raw.encode())
    releases = supplement.discover(Session(release_responses), dict.fromkeys(supplement.GROUP_SERIES, ""))

    assert len(releases) == 5
    assert forbidden not in {release.url for release in releases}


def test_optional_pagination_failure_preserves_discovery(release_responses):
    release_responses[f"{NBS}/sj/zxfb/index_1.html"] = requests.Timeout("offline")
    with pytest.warns(UserWarning, match="supplemental listing unavailable"):
        releases = supplement.discover(Session(release_responses), dict.fromkeys(supplement.GROUP_SERIES, ""))

    assert len(releases) == 5


def test_release_redirect_captures_final_url(repo, release_responses):
    import json
    url = next(url for url in release_responses if "2027012810123456789" in url)
    target = url.replace("2027012810123456789", "2027012810123456788")
    original = release_responses[url]
    release_responses[url] = Response(b"", 302, {"Location": target})
    release_responses[target] = original
    supplement.refresh(repo, Session(release_responses))
    records = [json.loads(p.read_text()) for p in (repo / ARCHIVE / "captures/records").glob("*.json")]
    match = next(r for r in records if r["requested_url"] == url)
    assert match["final_url"] == target
    assert len(records) == 5
