"""Object storage adapter (Aliyun OSS / MinIO) for COA and MSDS compliance documents."""

from __future__ import annotations

from pathlib import PurePosixPath


class ObjectStorageClient:
    """Unified object storage interface for raw material compliance documents."""

    def __init__(
        self,
        *,
        provider: str = "minio",
        endpoint: str = "http://127.0.0.1:9000",
        bucket: str = "xingchen-bio-docs",
        access_key: str = "",
        secret_key: str = "",
    ) -> None:
        self.provider = provider
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self.access_key = access_key
        self.secret_key = secret_key

    def build_object_key(self, *, company_id: int, category: str, filename: str) -> str:
        safe_name = PurePosixPath(filename).name
        return f"tenant-{company_id}/{category}/{safe_name}"

    def upload_bytes(
        self,
        *,
        company_id: int,
        category: str,
        filename: str,
        content: bytes,
        content_type: str = "application/pdf",
    ) -> str:
        """Upload binary content and return its accessible object URL.

        注意：SDK 尚未接入时必须显式失败，不能返回一个看似可用的 URL 让调用方误以为上传成功。
        """
        _ = (company_id, category, filename, content, content_type)
        raise NotImplementedError(
            f"对象存储（{self.provider}）SDK 尚未接入，请先配置 boto3 / oss2 凭证"
        )
