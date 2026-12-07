"""Configure the user-authorized DStar campaign through existing admin APIs.

Run inside the API container with its existing ADMIN_API_KEY. Default is a
read-only preview. --apply requires --backup and preserves unrelated campaigns.
"""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

LINK = "https://dstar.fyi/register?aff=NKQHLV9MYKL6&promo=A31FCBBA29A59C26"
IMAGE = "/sponsors/dstar.svg"
CAMPAIGNS = {
    "home_hero": (20, "GPT · Gemini，多模型一站接入", "GPT 6.2 · Gemini 4 系列\n按任务选分组，输入、输出与缓存用量分项可查。\n通过专属入口注册，优惠码已随链接带入。"),
    "relay_hub": (25, "GPT 与 Gemini，按分组选择", "GPT 6.2 / Gemini 4 · 多档分组\n模型广场列出输入、输出与缓存计费；渠道状态与使用记录可查。\n分组币种与倍率不同，请以站内对应列及实际账单为准。"),
    "openai_feed": (10, "GPT 6.2 按组接入，缓存用量看得见", "Astra / Sol 系列 · 分组报价与输入、输出、缓存分项可查。"),
    "openai_detail": (10, "需要 API？GPT 6.2 按组选择", "Astra / Sol 系列 · 查看分组与缓存计费，专属优惠入口已附码。"),
    "gemini_feed": (10, "Gemini 4 多模型，按任务选分组", "Neon / Carbon / Argon / Hydrogen · 模型覆盖与计费在模型广场查看。"),
    "gemini_detail": (10, "Gemini API，模型与用量透明可查", "Gemini 4 系列 · 分组计费、渠道状态与用量记录可查。"),
}
RELAY = {
    "name": "DStar", "url": LINK,
    "tagline": "GPT 与 Gemini，多模型按组接入",
    "description": "提供 GPT 6.2、Gemini 4 等模型分组。可在模型广场核对模型覆盖、输入/输出单价与缓存计费，并通过渠道状态、使用记录查看服务情况。不同分组的计费币种与倍率并不相同，长上下文和速度档位可能另有计价规则，以站内展示和实际账单为准。专属注册链接已包含推荐标识与优惠码。",
    "supported_models": ["gpt-6.2-astra", "gpt-6.2-sol", "gemini-4-neon", "gemini-4-carbon", "gemini-4-argon", "gemini-4-hydrogen"],
    "price_note": "按分组报价；币种与缓存计费见模型广场",
    "billing_note": "输入 / 输出 / 缓存分项计费",
    "tags": ["GPT", "Gemini", "模型广场", "用量可查"],
    "is_sponsored": True, "is_enabled": True, "sort_order": 101,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    def call(path, data=None, method=None):
        req = Request(args.api.rstrip("/") + "/api/v1/admin/" + path,
                      data=None if data is None else json.dumps(data).encode(), method=method,
                      headers={"X-Admin-Key": os.environ["ADMIN_API_KEY"], "Content-Type": "application/json"})
        with urlopen(req, timeout=20) as response:
            return json.load(response)
    ads, relays = call("ads"), call("relays")
    def is_dstar(row):
        return (row.get("sponsor_name") or row.get("name") or "").casefold() == "dstar" or urlsplit(row.get("url") or row.get("link_url") or "").hostname == "dstar.fyi"
    existing_relays = [r for r in relays if is_dstar(r)]
    if len(existing_relays) > 1:
        raise ValueError("Multiple DStar relays require reconciliation")
    for placement in CAMPAIGNS:
        if sum(is_dstar(r) and r["placement"] == placement for r in ads) > 1:
            raise ValueError("Duplicate DStar campaign: " + placement)
    print(json.dumps({"link": LINK, "placements": list(CAMPAIGNS), "relay_exists": bool(existing_relays), "apply": args.apply}))
    if not args.apply:
        return
    if args.backup is None:
        parser.error("--apply requires --backup")
    # API responses mask keys; save only the relevant reversible public fields.
    snapshot = {"ads": [{k: r.get(k) for k in ["id", "placement", "sponsor_name", "title", "description", "badge", "cta_text", "link_url", "image_url", "sort_order", "is_enabled"]} for r in ads],
                "relays": [{k: r.get(k) for k in ["id", *RELAY]} for r in relays]}
    with args.backup.open("x", encoding="utf-8") as output:
        json.dump(snapshot, output, ensure_ascii=False, indent=2)
    for placement, (order, title, description) in CAMPAIGNS.items():
        payload = {"placement": placement, "sponsor_name": "DStar", "title": title, "description": description,
                   "link_url": LINK, "image_url": IMAGE, "badge": "赞助", "cta_text": "注册体验", "sort_order": order, "is_enabled": True}
        existing = next((r for r in ads if is_dstar(r) and r["placement"] == placement), None)
        result = call("ads/" + str(existing["id"]) if existing else "ads", payload, "PATCH" if existing else "POST")
        print(json.dumps({"placement": placement, "id": result["id"]}))
    # No key or synthetic monitoring metrics: use verified catalogue copy only.
    existing = existing_relays[0] if existing_relays else None
    result = call("relays/" + str(existing["id"]) if existing else "relays", RELAY, "PATCH" if existing else "POST")
    print(json.dumps({"relay_id": result["id"]}))


if __name__ == "__main__":
    main()
