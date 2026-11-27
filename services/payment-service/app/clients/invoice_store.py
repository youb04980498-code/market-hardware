"""Private MinIO bucket holding invoice PDFs (step 20, ADR 0026).

The bucket has no anonymous access. One MinIO account, restricted to <bucket>/invoices/*, is shared by the
invoice worker (writes) and the Payments API (reads, after checking who may see the invoice).
"""
from io import BytesIO
from urllib.parse import urlparse

from ..core.config import invoice_settings

CONTENT_TYPE = 'application/pdf'


class StoreUnavailable(RuntimeError):
    pass


class InvoiceStore:
    def __init__(self, client, bucket):
        self.client, self.bucket = client, bucket

    @classmethod
    def from_env(cls):
        settings = invoice_settings()
        if not settings['access_key'] or not settings['secret_key']:
            raise StoreUnavailable('INVOICE_STORE_NOT_CONFIGURED')
        from minio import Minio
        endpoint = urlparse(settings['endpoint'])
        # Explicit region: the restricted account may not call GetBucketLocation.
        client = Minio(endpoint.netloc, access_key=settings['access_key'], secret_key=settings['secret_key'],
                       secure=endpoint.scheme == 'https', region='us-east-1')
        return cls(client, settings['bucket'])

    def put(self, key, data):
        try:
            self.client.put_object(self.bucket, key, BytesIO(data), len(data), content_type=CONTENT_TYPE)
        except Exception as exc:  # noqa: BLE001 -- any storage failure is retried by the worker
            raise StoreUnavailable(type(exc).__name__) from None

    def get(self, key):
        """The PDF bytes, or None when the object does not exist (historical invoices have no document)."""
        from minio.error import S3Error
        response = None
        try:
            response = self.client.get_object(self.bucket, key)
            return response.read()
        except S3Error as exc:
            if exc.code in ('NoSuchKey', 'NoSuchObject'):
                return None
            raise StoreUnavailable(exc.code) from None
        except Exception as exc:  # noqa: BLE001
            raise StoreUnavailable(type(exc).__name__) from None
        finally:
            if response is not None:
                response.close()
                response.release_conn()
