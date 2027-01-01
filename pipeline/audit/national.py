"""Read reviewed monthly national-data captures by exact concept and measure."""

from decimal import Decimal
import hashlib
import json
import re

BASE = "https://data.stats.gov.cn/dg/website/publicrelease/web/external/"
PORTAL = "https://data.stats.gov.cn/dg/website/page.html#/pc/national/monthData"
RETAIL = {
    "社会消费品零售总额": "total",
    "限上单位消费品零售额": "above-quota",
    "乡村社会消费品零售总额": "rural",
    "城镇社会消费品零售总额": "urban",
    "餐饮收入": "catering",
    "商品零售": "goods",
    "限上单位餐饮收入": "above-quota-catering",
    "限上单位商品零售类值": "above-quota-goods",
}
MEASURES = {
    "当期值": ("m", "亿元"),
    "累计值": ("ytd", "亿元"),
    "同比增长": ("m_yoy", "%"),
    "累计增长": ("ytd_yoy", "%"),
}
# The food basket changed in 2026. The current ID cannot verify earlier baskets.
BINDINGS = {
    "00f5d26484104d8b8cced5f1658890aa": (
        "nbs-cpi-food-yoy",
        "m",
        "食品烟酒类居民消费价格指数(上年同月=100)",
        2016,
        2020,
    ),
    "fce9ac527a74442ea0031eb6b37f52ad": (
        "nbs-cpi-food-yoy",
        "m",
        "食品烟酒类居民消费价格指数(上年同月=100)",
        2021,
        2025,
    ),
    "42c2d9b5d1b749c4b68c2cbd2e3d4a42": (
        "nbs-cpi-food-yoy",
        "m",
        "食品烟酒及在外餐饮类居民消费价格指数(上年同月=100)",
        2026,
        2026,
    ),
    "c2050e97c49a4763a6d0f0f38bf0b4ed": (
        "nbs-cpi-core-yoy",
        "m",
        "不包括食品和能源居民消费价格指数(上年同月=100)",
        2021,
        2025,
    ),
    "71be3d43d2fb44188199840272463ae0": (
        "nbs-cpi-core-yoy",
        "m",
        "不包括食品和能源居民消费价格指数(上年同月=100)",
        2026,
        2026,
    ),
    "21e7072e9f384209aedb56e69a18216e": (
        "nbs-industrial-va",
        "ytd",
        "规上工业增加值累计增长(%)",
        2015,
        2026,
    ),
    "ef1b1765960d45a29b4d7c4ca91be916": (
        "nbs-industrial-va",
        "m",
        "规上工业增加值同比增长(%)",
        2015,
        2026,
    ),
    "a09aa989bdcf4cffa2021795722eb916": ("cflp-pmi-mfg", "m", "制造业采购经理指数(%)", 2005, 2026),
}


def binding(meta):
    title = "".join(meta["i_showname"].split())
    if meta["_id"] in BINDINGS:
        sid, field, expected, start, end = BINDINGS[meta["_id"]]
        if title == expected and meta["du_name"] == "%":
            return sid, field, start, end
    for name, short in RETAIL.items():
        for measure, (field, unit) in MEASURES.items():
            if title == f"{name}{measure}({unit})" and meta["du_name"] == unit:
                return "nbs-retail-" + short, field, 1985, 2019
    raise ValueError("unrecognized national indicator: " + title)


def load_national(archive):
    meta, result, definitions = {}, {}, {}
    files = json.loads((archive / "national-sources.json").read_text())
    for name in sorted(files, key=lambda s: ("/values_" in s, s)):
        if not re.fullmatch(r"(?:retail-)?dg/(?:values|indicators)_[a-f0-9]{32}_\d+T\d+Z\.json", name):
            raise ValueError(name)
        path = archive / name
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != files[name]:
            raise ValueError(f"checksum mismatch: {name}")
        payload = json.loads(raw)
        response = payload["response"]
        if response["success"] is not True:
            raise ValueError(name)
        if "/indicators_" in name:
            for row in response["data"]["list"]:
                if payload["url"] != BASE + "new/queryIndicatorsByCid?cid=" + row["catalogid"]:
                    raise ValueError(f"unexpected indicator catalog {name}")
                meta[row["_id"]] = row
                definitions[row["_id"]] = path
            continue
        request = payload["request"]
        iid = request["id"]
        info = meta[iid]
        if (
            payload["url"] != BASE + "getEsDataByIndicatorIdAndDa"
            or request["cid"] != info["catalogid"]
            or request["da"] != "000000000000"
            or not path.name.startswith("values_" + iid + "_")
        ):
            raise ValueError(f"wrong national data request: {name}")
        sid, field, start, end = binding(info)
        for row in response["data"]:
            code = row["dt"]
            if (
                code not in request["dts"]
                or not re.fullmatch(r"\d{4}(?:0[1-9]|1[0-2])MM", code)
                or row["code"] != request["da"]
            ):
                raise ValueError(f"wrong date or geography: {name}")
            if (
                sid == "nbs-industrial-va"
                and field == "m"
                and code.endswith("02MM")
                and start <= int(code[:4]) <= end
                and row.get("v") in (None, "")
            ):
                if "不再单独发布2月份当月数据" not in info["i_annotation"]:
                    raise ValueError("no support for a combined release")
                result[sid, code[:4] + "-02", field] = dict(
                    value=None,
                    path=definitions[iid],
                    url=PORTAL,
                    indicator=iid,
                    locator="规模以上工业增加值 · 指标说明 · 1-2 月合并发布",
                )
            if row.get("v") in (None, "") or not start <= int(code[:4]) <= end:
                continue
            if row["unit"] != info["du_name"]:
                raise ValueError(f"unit disagrees with indicator: {name}")
            key = sid, code[:4] + "-" + code[4:6], field
            value = Decimal(row["v"])
            if not value.is_finite() or (key in result and Decimal(str(result[key]["value"])) != value):
                raise ValueError(f"conflicting national data: {key}")
            result[key] = dict(
                value=float(value),
                url=PORTAL,
                path=path,
                indicator=iid,
                locator=info["i_showname"].strip() + " · " + code,
                sha256=files[name],
            )
    return result
