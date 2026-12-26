# 材料下载 _SingleRangeFileResponse 的 HTTP Range 行为（审核工作区 #246）：
#   单段 206、多段退整份 200、起点越界 416、起点大于终点 400、文件不存在 404；所有响应禁止缓存。
#   安全要点：多段写法（逗号分隔等）绝不进入 Starlette 的多段合并（Range DoS），一律当作没有 Range 返回整份；
#   响应头前先打开文件、只从该句柄读。内容为合成字节，不含任何案件信息。
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.material import (
    _BACKWARDS_RANGE,
    _NO_STORE,
    NOT_FOUND,
    _SingleRangeFileResponse,
)

# 256 字节、内容已知（0..255）：便于逐段比对取到的正是请求的区间
_BODY = bytes(range(256))


@pytest.fixture
def served(tmp_path):
    """挂一个只返回 _SingleRangeFileResponse 的最小应用，返回 (client, 文件路径)。"""
    path = tmp_path / "material.bin"
    path.write_bytes(_BODY)
    app = FastAPI()

    @app.get("/f")
    async def _f():  # noqa: ANN202 - 测试内联路由
        return _SingleRangeFileResponse(
            str(path), media_type="application/pdf", headers=_NO_STORE
        )

    return TestClient(app), path


def _no_store(res) -> None:
    assert "no-store" in res.headers["cache-control"]


def test_full_download_is_200_whole_file(served):
    client, _ = served
    res = client.get("/f")
    assert res.status_code == 200
    assert res.content == _BODY
    assert res.headers["content-length"] == "256"
    assert "content-range" not in res.headers
    _no_store(res)


def test_single_range_returns_206_exact_slice(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=0-9"})
    assert res.status_code == 206
    assert res.content == _BODY[0:10]
    assert res.headers["content-range"] == "bytes 0-9/256"
    assert res.headers["content-length"] == "10"
    _no_store(res)


def test_open_ended_range_reads_to_eof(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=10-"})
    assert res.status_code == 206
    assert res.content == _BODY[10:256]
    assert res.headers["content-range"] == "bytes 10-255/256"


def test_suffix_range_reads_last_n_bytes(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=-10"})
    assert res.status_code == 206
    assert res.content == _BODY[246:256]
    assert res.headers["content-range"] == "bytes 246-255/256"


def test_range_end_beyond_size_is_clamped(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=250-999"})
    assert res.status_code == 206
    assert res.content == _BODY[250:256]
    assert res.headers["content-range"] == "bytes 250-255/256"


def test_multiple_ranges_fall_back_to_full_200(served):
    # 关键安全属性：多段一律退整份，绝不走 Starlette 的多段合并（Range DoS 的二次方开销点）
    client, _ = served
    for header in ("bytes=0-9,20-29", "bytes=0-9, 20-29", "bytes=0-1,2-3,4-5"):
        res = client.get("/f", headers={"Range": header})
        assert res.status_code == 200, header
        assert res.content == _BODY
        assert "content-range" not in res.headers
        _no_store(res)


def test_unknown_unit_falls_back_to_full_200(served):
    # 非 bytes 单位、非单段写法：当作没有 Range 返回整份
    client, _ = served
    for header in ("items=0-9", "bytes=abc", "bytes=0-9x"):
        res = client.get("/f", headers={"Range": header})
        assert res.status_code == 200, header
        assert res.content == _BODY


def test_start_beyond_size_is_416(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=256-300"})
    assert res.status_code == 416
    assert res.headers["content-range"] == "*/256"
    _no_store(res)


def test_suffix_larger_than_size_is_416(served):
    # 口径保持与升级前一致：bytes=-n 的 n 超过文件长度回 416（起点落到负数）
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=-999"})
    assert res.status_code == 416
    assert res.headers["content-range"] == "*/256"
    _no_store(res)


def test_backwards_range_is_400_chinese(served):
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=20-10"})
    assert res.status_code == 400
    assert res.text == _BACKWARDS_RANGE
    _no_store(res)


def test_missing_file_is_404_no_store(tmp_path):
    app = FastAPI()
    gone = tmp_path / "不存在.bin"

    @app.get("/f")
    async def _f():  # noqa: ANN202
        return _SingleRangeFileResponse(
            str(gone), media_type="application/pdf", headers=_NO_STORE
        )

    res = TestClient(app).get("/f")
    assert res.status_code == 404
    assert res.json() == {"detail": NOT_FOUND}
    _no_store(res)


def test_if_range_matching_etag_serves_206(served):
    client, _ = served
    etag = client.get("/f").headers["etag"]
    res = client.get("/f", headers={"Range": "bytes=0-9", "If-Range": etag})
    assert res.status_code == 206
    assert res.content == _BODY[0:10]


def test_if_range_matching_last_modified_serves_206(served):
    client, _ = served
    last_modified = client.get("/f").headers["last-modified"]
    res = client.get("/f", headers={"Range": "bytes=0-9", "If-Range": last_modified})
    assert res.status_code == 206


def test_if_range_mismatch_serves_full_200(served):
    # If-Range 既非当前 ETag 也非 Last-Modified：文件已变，退整份
    client, _ = served
    res = client.get("/f", headers={"Range": "bytes=0-9", "If-Range": '"stale-etag"'})
    assert res.status_code == 200
    assert res.content == _BODY


@pytest.fixture
def served_empty(tmp_path):
    """挂一个返回 0 字节文件的最小应用，返回 client，固化 size=0 边界。"""
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    app = FastAPI()

    @app.get("/f")
    async def _f():  # noqa: ANN202 - 测试内联路由
        return _SingleRangeFileResponse(
            str(path), media_type="application/pdf", headers=_NO_STORE
        )

    return TestClient(app)


def test_empty_file_full_download_is_200_zero_length(served_empty):
    """固化 size=0 边界（#450）：无 Range 时整份下载回 200、Content-Length 0、空内容、无 Content-Range。"""
    res = served_empty.get("/f")
    assert res.status_code == 200
    assert res.content == b""
    assert res.headers["content-length"] == "0"
    assert "content-range" not in res.headers
    _no_store(res)


def test_empty_file_any_range_is_416(served_empty):
    """固化 size=0 边界（#450）：空文件起点必落在 [0,0) 之外，任何单段 Range 都回 416、Content-Range */0。

    实测 bytes=0-0 / bytes=0- / bytes=-1 在 0 字节文件上均走 _RangeBeyondSize 分支（416），
    因为 _requested_range 的 `0 <= start < size` 在 size=0 时恒不成立。
    """
    for header in ("bytes=0-0", "bytes=0-", "bytes=-1"):
        res = served_empty.get("/f", headers={"Range": header})
        assert res.status_code == 416, header
        assert res.headers["content-range"] == "*/0", header
        assert res.content == b"", header
        _no_store(res)
