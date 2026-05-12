"""
S3 Document Storage Integration for WorkersCorner.

Provides PrivateS3Storage class using django-storages + boto3 for secure
document storage with UUID-based filenames and content-type validation.
"""

import logging
import uuid
from typing import Optional

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from django.conf import settings
from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

# Content-type validation constants
ALLOWED_IDENTITY_CONTENT_TYPES = [
    'application/pdf',
    'image/jpeg',
    'image/png',
]

ALLOWED_CERTIFICATION_CONTENT_TYPES = [
    'application/pdf',
    'image/jpeg',
    'image/png',
]

# File size limits (in bytes)
MAX_IDENTITY_DOC_SIZE = 10 * 1024 * 1024  # 10MB
MAX_CERTIFICATION_SIZE = 5 * 1024 * 1024    # 5MB


class PrivateS3Storage:
    """
    Private S3 storage backend for sensitive documents.

    Features:
    - UUID-based filenames to prevent enumeration attacks
    - Content-type validation (PDF, JPG, PNG only)
    - File size enforcement (10MB identity, 5MB certifications)
    - Pre-signed URL generation for secure document viewing
    - Upload to private S3 bucket with no public access
    """

    def __init__(self):
        self.bucket_name = getattr(settings, 'AWS_S3_DOCUMENT_BUCKET', None)
        if not self.bucket_name:
            raise ValueError('AWS_S3_DOCUMENT_BUCKET setting is required.')

        self.region_name = getattr(settings, 'AWS_S3_REGION_NAME', 'us-east-1')
        self.expiration = getattr(settings, 'AWS_S3_DOCUMENT_EXPIRATION', 900)
        self._client = None

    @property
    def client(self):
        """Lazy-load S3 client."""
        if self._client is None:
            self._client = boto3.client(
                's3',
                region_name=self.region_name,
                config=Config(
                    signature_version='s3v4',
                    retries={'max_attempts': 3, 'mode': 'standard'}
                ),
            )
        return self._client

    def _generate_key(self, user_id: str, document_type: str, original_filename: str) -> str:
        """
        Generate a unique S3 key with UUID-based filename.

        Args:
            user_id: The user's UUID as a string.
            document_type: 'identity', 'certification', or 'relocation_proof'.
            original_filename: Original filename to extract extension.

        Returns:
            S3 object key string.
        """
        # Extract extension from original filename
        ext = original_filename.split('.')[-1].lower() if '.' in original_filename else ''
        if ext not in ('pdf', 'jpg', 'jpeg', 'png'):
            ext = 'bin'
        elif ext == 'jpeg':
            ext = 'jpg'

        unique_id = uuid.uuid4().hex
        timestamp = uuid.uuid1().hex[:8]

        return f"documents/{document_type}/{user_id}/{timestamp}_{unique_id}.{ext}"

    def _validate_content_type(self, content_type: str, allowed_types: list) -> None:
        """
        Validate the content type of an uploaded file.

        Args:
            content_type: MIME type of the file.
            allowed_types: List of allowed MIME types.

        Raises:
            ValidationError: If content type is not allowed.
        """
        if not content_type or content_type not in allowed_types:
            raise ValidationError(
                f"Invalid file type: {content_type}. Allowed types: "
                f"{', '.join(allowed_types)}"
            )

    def _validate_file_size(self, file_size: int, max_size: int, label: str = 'file') -> None:
        """
        Validate the file size is within limits.

        Args:
            file_size: Size of the file in bytes.
            max_size: Maximum allowed size in bytes.
            label: Human-readable label for error messages.

        Raises:
            ValidationError: If file size exceeds limit.
        """
        if file_size > max_size:
            max_mb = max_size / (1024 * 1024)
            actual_mb = file_size / (1024 * 1024)
            raise ValidationError(
                f"{label} too large: {actual_mb:.1f}MB. Maximum allowed: {max_mb:.0f}MB."
            )

    def upload_identity_document(self, user_id: str, file_obj) -> str:
        """
        Upload an identity document to private S3 bucket.

        Args:
            user_id: User's UUID string.
            file_obj: File-like object with 'name', 'content_type', and 'size' attributes.

        Returns:
            S3 object key of the uploaded file.

        Raises:
            ValidationError: If content type or size is invalid.
            ClientError: If S3 upload fails.
        """
        content_type = getattr(file_obj, 'content_type', '')
        if not content_type:
            content_type = 'application/octet-stream'

        self._validate_content_type(content_type, ALLOWED_IDENTITY_CONTENT_TYPES)

        file_size = getattr(file_obj, 'size', None)
        if file_size is not None:
            self._validate_file_size(file_size, MAX_IDENTITY_DOC_SIZE, 'Identity document')

        key = self._generate_key(user_id, 'identity', file_obj.name)

        try:
            self.client.upload_fileobj(
                file_obj,
                self.bucket_name,
                key,
                ExtraArgs={
                    'ContentType': content_type,
                    'ACL': 'private',
                    'ServerSideEncryption': 'AES256',
                    'Metadata': {
                        'user-id': str(user_id),
                        'document-type': 'identity',
                    }
                }
            )
            logger.info(f"Identity document uploaded: s3://{self.bucket_name}/{key}")
            return key
        except ClientError as e:
            logger.error(f"S3 upload failed for identity document: {e}")
            raise

    def upload_certification(self, user_id: str, file_obj) -> str:
        """
        Upload a certification document to private S3 bucket.

        Args:
            user_id: User's UUID string.
            file_obj: File-like object with 'name', 'content_type', and 'size' attributes.

        Returns:
            S3 object key of the uploaded file.

        Raises:
            ValidationError: If content type or size is invalid.
            ClientError: If S3 upload fails.
        """
        content_type = getattr(file_obj, 'content_type', '')
        if not content_type:
            content_type = 'application/octet-stream'

        self._validate_content_type(content_type, ALLOWED_CERTIFICATION_CONTENT_TYPES)

        file_size = getattr(file_obj, 'size', None)
        if file_size is not None:
            self._validate_file_size(file_size, MAX_CERTIFICATION_SIZE, 'Certification')

        key = self._generate_key(user_id, 'certification', file_obj.name)

        try:
            self.client.upload_fileobj(
                file_obj,
                self.bucket_name,
                key,
                ExtraArgs={
                    'ContentType': content_type,
                    'ACL': 'private',
                    'ServerSideEncryption': 'AES256',
                    'Metadata': {
                        'user-id': str(user_id),
                        'document-type': 'certification',
                    }
                }
            )
            logger.info(f"Certification uploaded: s3://{self.bucket_name}/{key}")
            return key
        except ClientError as e:
            logger.error(f"S3 upload failed for certification: {e}")
            raise

    def upload_relocation_proof(self, user_id: str, file_obj) -> str:
        """
        Upload a relocation proof document to private S3 bucket.

        Args:
            user_id: User's UUID string.
            file_obj: File-like object with 'name', 'content_type', and 'size' attributes.

        Returns:
            S3 object key of the uploaded file.

        Raises:
            ValidationError: If content type or size is invalid.
            ClientError: If S3 upload fails.
        """
        content_type = getattr(file_obj, 'content_type', '')
        if not content_type:
            content_type = 'application/octet-stream'

        self._validate_content_type(content_type, ALLOWED_IDENTITY_CONTENT_TYPES)

        file_size = getattr(file_obj, 'size', None)
        if file_size is not None:
            self._validate_file_size(file_size, MAX_IDENTITY_DOC_SIZE, 'Relocation proof')

        key = self._generate_key(user_id, 'relocation_proof', file_obj.name)

        try:
            self.client.upload_fileobj(
                file_obj,
                self.bucket_name,
                key,
                ExtraArgs={
                    'ContentType': content_type,
                    'ACL': 'private',
                    'ServerSideEncryption': 'AES256',
                    'Metadata': {
                        'user-id': str(user_id),
                        'document-type': 'relocation_proof',
                    }
                }
            )
            logger.info(f"Relocation proof uploaded: s3://{self.bucket_name}/{key}")
            return key
        except ClientError as e:
            logger.error(f"S3 upload failed for relocation proof: {e}")
            raise

    def generate_presigned_url(self, s3_key: str, expiration: int = 900) -> Optional[str]:
        """
        Generate a pre-signed URL for temporary secure access to a private S3 object.

        Args:
            s3_key: The S3 object key.
            expiration: URL validity in seconds (default 15 minutes, max 1 hour).

        Returns:
            Pre-signed URL string, or None if generation fails.
        """
        if not s3_key:
            return None

        # Cap expiration at 1 hour for security
        expiration = min(expiration, 3600)
        expiration = max(expiration, 60)  # Minimum 1 minute

        try:
            url = self.client.generate_presigned_url(
                'get_object',
                Params={
                    'Bucket': self.bucket_name,
                    'Key': s3_key,
                },
                ExpiresIn=expiration,
            )
            return url
        except ClientError as e:
            logger.error(f"Failed to generate pre-signed URL for {s3_key}: {e}")
            return None

    def delete_document(self, s3_key: str) -> bool:
        """
        Delete a document from S3.

        Args:
            s3_key: The S3 object key to delete.

        Returns:
            True if deleted successfully, False otherwise.
        """
        if not s3_key:
            return False

        try:
            self.client.delete_object(
                Bucket=self.bucket_name,
                Key=s3_key,
            )
            logger.info(f"Document deleted: s3://{self.bucket_name}/{s3_key}")
            return True
        except ClientError as e:
            logger.error(f"Failed to delete document {s3_key}: {e}")
            return False


# Module-level singleton
private_s3_storage = PrivateS3Storage()
