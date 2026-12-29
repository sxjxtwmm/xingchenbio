"""SPU 列表需要直接携带完整 SKU 明细，供前端列表默认展开展示。"""


def test_spu_list_returns_all_skus_while_preview_stays_compact(client, auth_headers):
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "完整SKU列表测试原料-20261226"},
    ).get_json()["data"]

    sku_codes = [f"FULL-SKU-{index:02d}" for index in range(1, 5)]
    for index, sku_code in enumerate(sku_codes, start=1):
        response = client.post(
            "/api/v1/products/skus",
            headers=auth_headers,
            json={
                "product_id": spu["id"],
                "sku_code": sku_code,
                "package_size": f"{index}kg/袋",
                "grade": "食品级",
            },
        )
        assert response.status_code == 201

    response = client.get(
        "/api/v1/products/spus?keyword=完整SKU列表测试原料-20261226",
        headers=auth_headers,
    )

    assert response.status_code == 200
    items = response.get_json()["data"]["items"]
    assert len(items) == 1

    item = items[0]
    assert item["id"] == spu["id"]
    assert item["sku_count"] == 4
    assert len(item["sku_preview"]) == 3
    assert [sku["sku_code"] for sku in item["skus"]] == sku_codes
    assert all(sku["package_size"] for sku in item["skus"])

    summary = client.get("/api/v1/products/catalog-summary", headers=auth_headers)
    assert summary.status_code == 200
    summary_data = summary.get_json()["data"]
    assert summary_data["spu_count"] == 1
    assert summary_data["active_sku_count"] == 4
    assert summary_data["in_stock_sku_count"] == 0
    assert summary_data["missing_cost_sku_count"] == 4


def test_sku_catalog_is_sku_first_paginated_and_filterable(client, auth_headers):
    suffix = "SKU平铺测试-20261226"
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": suffix, "category": "测试分类"},
    ).get_json()["data"]

    first = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": "FLAT-SKU-01",
            "package_size": "1kg/袋",
            "grade": "食品级",
            "extraction_method": "水提",
            "test_method": "HPLC",
        },
    ).get_json()["data"]
    client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": "FLAT-SKU-02",
            "package_size": "5kg/桶",
            "grade": "饲料级",
        },
    )

    response = client.get(
        f"/api/v1/products/skus/catalog?keyword={suffix}&page=1&page_size=1",
        headers=auth_headers,
    )

    assert response.status_code == 200
    payload = response.get_json()["data"]
    assert payload["pagination"]["total"] == 2
    assert payload["pagination"]["page_size"] == 1
    assert len(payload["items"]) == 1

    newest = payload["items"][0]
    assert newest["product_id"] == spu["id"]
    assert newest["product_name"] == suffix
    assert newest["category"] == "测试分类"
    assert newest["product_status"] == 1
    assert newest["cost_source"] in {"BATCH", "QUOTE", "PURCHASE", "NONE"}
    assert "available_qty" in newest

    filtered = client.get(
        "/api/v1/products/skus/catalog"
        f"?keyword={suffix}&grade=食品级&extraction_method=水提&test_method=HPLC",
        headers=auth_headers,
    ).get_json()["data"]

    assert filtered["pagination"]["total"] == 1
    assert filtered["items"][0]["id"] == first["id"]
    assert filtered["items"][0]["sku_code"] == "FLAT-SKU-01"


def test_sku_catalog_includes_placeholder_for_spu_without_sku(client, auth_headers):
    suffix = "无规格SPU占位测试-20261226"
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": suffix, "category": "待建规格分类"},
    ).get_json()["data"]

    response = client.get(
        f"/api/v1/products/skus/catalog?keyword={suffix}&page=1&page_size=20",
        headers=auth_headers,
    )

    assert response.status_code == 200
    payload = response.get_json()["data"]
    assert payload["pagination"]["total"] == 1
    item = payload["items"][0]
    assert item["id"] is None
    assert item["product_id"] == spu["id"]
    assert item["product_name"] == suffix
    assert item["category"] == "待建规格分类"
    assert item["is_placeholder"] is True
    assert item["cost_source"] == "NONE"
    assert item["available_qty"] == "0.0000"
