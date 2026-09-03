"""S3-compatible object storage for generated report artifacts.

DATABASE_DESIGN.md §5 puts report bodies in object storage under
`reports/run_<id>/…` and keeps only a pointer (`storage_key`) in Postgres.
Locally that store is MinIO; in production any S3-compatible endpoint works via
the OBJECT_STORAGE_* settings.
"""
import logging
import time
from typing import Dict, Optional

from api.config import settings

logger = logging.getLogger("traject.services.storage")

# In-process fallback used only when no object store can be reached (e.g. the
# in-process test suite, which runs the ASGI app with no infrastructure). It
# keeps report generation working there without hiding a real outage: every use
# logs a warning and `/health/ready` still reports object_storage as false.
_MEM_OBJECTS: Dict[str, str] = {}

# How long to stop retrying after the store is found unreachable, so a single
# outage does not add S3 connect timeouts to every subsequent request.
_UNAVAILABLE_COOLDOWN_SECONDS = 30

# Content types for the formats Traject emits.
_CONTENT_TYPES = {
    "json": "application/json",
    "md": "text/markdown",
    "markdown": "text/markdown",
    "csv": "text/csv",
    "pdf": "application/pdf",
}


class ObjectStorageService:
    """Thin wrapper over the S3 API used for evaluation report artifacts."""

    def __init__(self):
        self._client = None
        self._bucket_ready = False
        self._unavailable_until = 0.0

    @property
    def bucket(self) -> str:
        return settings.OBJECT_STORAGE_BUCKET

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "s3",
                endpoint_url=settings.OBJECT_STORAGE_ENDPOINT,
                aws_access_key_id=settings.OBJECT_STORAGE_ACCESS_KEY,
                aws_secret_access_key=settings.OBJECT_STORAGE_SECRET_KEY,
                region_name=settings.OBJECT_STORAGE_REGION,
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=3,
                    read_timeout=10,
                    retries={"max_attempts": 2},
                ),
            )
        except Exception as e:
            logger.warning(f"Object storage client unavailable: {e}")
            self._client = None
        return self._client

    def ensure_bucket(self) -> bool:
        """Creates the reports bucket if it does not already exist."""
        if self._bucket_ready:
            return True
        if time.monotonic() < self._unavailable_until:
            return False
        client = self._get_client()
        if client is None:
            self._unavailable_until = time.monotonic() + _UNAVAILABLE_COOLDOWN_SECONDS
            return False
        try:
            client.head_bucket(Bucket=self.bucket)
            self._bucket_ready = True
        except Exception:
            try:
                client.create_bucket(Bucket=self.bucket)
                self._bucket_ready = True
                logger.info(f"Created object storage bucket '{self.bucket}'")
            except Exception as e:
                logger.error(f"Could not create bucket '{self.bucket}': {e}")
                self._unavailable_until = time.monotonic() + _UNAVAILABLE_COOLDOWN_SECONDS
                return False
        return self._bucket_ready

    @staticmethod
    def report_key(evaluation_run_id: str, fmt: str) -> str:
        """Builds the DATABASE_DESIGN.md §5 key layout for a report artifact."""
        return f"reports/run_{evaluation_run_id}/report.{fmt}"

    def put_object(self, key: str, body: str, fmt: str) -> Optional[str]:
        """Writes an artifact and returns its storage key, or None on failure."""
        if not self.ensure_bucket():
            logger.warning(
                f"No object store reachable; holding '{key}' in the in-process "
                f"fallback only. This is expected in the in-process test suite "
                f"and a fault anywhere else."
            )
            _MEM_OBJECTS[key] = body
            return key
        client = self._get_client()
        if client is None:
            _MEM_OBJECTS[key] = body
            return key
        try:
            client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=body.encode("utf-8"),
                ContentType=_CONTENT_TYPES.get(fmt, "application/octet-stream"),
            )
            logger.info(f"Wrote report artifact s3://{self.bucket}/{key}")
            return key
        except Exception as e:
            logger.error(f"Failed writing object '{key}': {e}")
            return None

    def get_object(self, key: str) -> Optional[str]:
        """Reads an artifact back as text, or None if it cannot be fetched."""
        client = self._get_client()
        if client is not None:
            try:
                res = client.get_object(Bucket=self.bucket, Key=key)
                return res["Body"].read().decode("utf-8")
            except Exception as e:
                logger.warning(f"Failed reading object '{key}': {e}")
        return _MEM_OBJECTS.get(key)

    def health(self) -> bool:
        """Readiness probe: can we reach the store and see the bucket?"""
        client = self._get_client()
        if client is None:
            return False
        try:
            client.list_buckets()
            return True
        except Exception:
            return False


storage_service = ObjectStorageService()
