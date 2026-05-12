"""
Document Upload Handlers for WorkersCorner.

Provides high-level functions for handling identity documents, certifications,
and relocation proof uploads to S3 with pre-signed URL generation.
"""

import logging
from typing import List, Optional

from botocore.exceptions import ClientError
from django.core.exceptions import ValidationError

from .storage import private_s3_storage

logger = logging.getLogger(__name__)


def handle_identity_document_upload(user, file_obj) -> str:
    """
    Handle identity document upload for a user.

    Args:
        user: User model instance.
        file_obj: Uploaded file object with 'name', 'content_type', 'size'.

    Returns:
        S3 object key of the uploaded identity document.

    Raises:
        ValidationError: If file type or size is invalid.
        ClientError: If S3 upload fails.
    """
    user_id = str(user.id)

    try:
        s3_key = private_s3_storage.upload_identity_document(user_id, file_obj)

        # Update user model with the S3 key
        user.identity_document_url = s3_key
        user.save(update_fields=['identity_document_url', 'updated_at'])

        logger.info(f"Identity document uploaded for user {user_id}: {s3_key}")
        return s3_key

    except ValidationError:
        raise
    except ClientError as e:
        logger.error(f"S3 upload failed for user {user_id} identity document: {e}")
        raise


def handle_certifications_upload(user, files: List) -> List[str]:
    """
    Handle bulk certification uploads for a user.

    Args:
        user: User model instance.
        files: List of uploaded file objects.

    Returns:
        List of S3 object keys for the uploaded certifications.

    Raises:
        ValidationError: If any file type or size is invalid.
        ClientError: If any S3 upload fails.
    """
    user_id = str(user.id)
    s3_keys = []
    errors = []

    for idx, file_obj in enumerate(files):
        try:
            s3_key = private_s3_storage.upload_certification(user_id, file_obj)
            s3_keys.append(s3_key)
        except ValidationError as e:
            errors.append(f"File {idx + 1} ({file_obj.name}): {e.message}")
        except ClientError as e:
            errors.append(f"File {idx + 1} ({file_obj.name}): Upload failed")

    if errors:
        # Clean up any uploaded files on partial failure
        for key in s3_keys:
            private_s3_storage.delete_document(key)
        raise ValidationError("Certification upload failed: " + "; ".join(errors))

    # Merge with existing certification URLs
    existing_certs = list(user.certification_urls) if user.certification_urls else []
    all_certs = existing_certs + s3_keys

    user.certification_urls = all_certs
    user.save(update_fields=['certification_urls', 'updated_at'])

    logger.info(f"Certifications uploaded for user {user_id}: {len(s3_keys)} files")
    return s3_keys


def handle_relocation_proof_upload(user, file_obj) -> str:
    """
    Handle relocation proof document upload.

    Args:
        user: User model instance (must be INDIVIDUAL).
        file_obj: Uploaded file object.

    Returns:
        S3 object key of the uploaded relocation proof.

    Raises:
        ValidationError: If file type or size is invalid.
        ClientError: If S3 upload fails.
    """
    user_id = str(user.id)

    try:
        s3_key = private_s3_storage.upload_relocation_proof(user_id, file_obj)
        logger.info(f"Relocation proof uploaded for user {user_id}: {s3_key}")
        return s3_key

    except ValidationError:
        raise
    except ClientError as e:
        logger.error(f"S3 upload failed for user {user_id} relocation proof: {e}")
        raise


def generate_presigned_url(s3_key: str, expiration: int = 900) -> Optional[str]:
    """
    Generate a pre-signed URL for viewing a private S3 document.

    Args:
        s3_key: S3 object key (can be stored as identity_document_url or
                in certification_urls list).
        expiration: URL validity in seconds (default 15 minutes).

    Returns:
        Pre-signed URL string, or None if s3_key is empty/None.
    """
    if not s3_key:
        return None

    # If s3_key looks like a full URL, extract just the key part
    if s3_key.startswith('http'):
        s3_key = _extract_key_from_url(s3_key)

    return private_s3_storage.generate_presigned_url(s3_key, expiration=expiration)


def generate_presigned_urls(s3_keys: List[str], expiration: int = 900) -> List[str]:
    """
    Generate pre-signed URLs for multiple S3 keys.

    Args:
        s3_keys: List of S3 object keys.
        expiration: URL validity in seconds (default 15 minutes).

    Returns:
        List of pre-signed URLs (None for keys that failed).
    """
    urls = []
    for key in s3_keys:
        url = generate_presigned_url(key, expiration=expiration)
        urls.append(url)
    return urls


def _extract_key_from_url(url: str) -> str:
    """
    Extract S3 object key from a full S3 URL.

    Handles URLs like:
    - https://bucket.s3.amazonaws.com/documents/identity/xxx/yyy.pdf
    - https://s3.region.amazonaws.com/bucket/documents/identity/xxx/yyy.pdf

    Args:
        url: Full S3 URL.

    Returns:
        S3 object key.
    """
    # Try virtual-hosted style: bucket.s3.amazonaws.com/key
    if '.s3.amazonaws.com/' in url:
        return url.split('.s3.amazonaws.com/', 1)[1]

    # Try path-style: s3.region.amazonaws.com/bucket/key
    if 'amazonaws.com/' in url:
        parts = url.split('amazonaws.com/', 1)[1]
        # Remove bucket name from start
        if '/' in parts:
            return parts.split('/', 1)[1]

    # Fallback: return as-is (it might already be just a key)
    return url


def delete_user_document(user, s3_key: str, doc_type: str = 'identity') -> bool:
    """
    Delete a user's document from S3 and update their record.

    Args:
        user: User model instance.
        s3_key: S3 object key to delete.
        doc_type: 'identity' or 'certification'.

    Returns:
        True if deleted successfully.
    """
    success = private_s3_storage.delete_document(s3_key)

    if success:
        if doc_type == 'identity' and user.identity_document_url == s3_key:
            user.identity_document_url = None
            user.save(update_fields=['identity_document_url', 'updated_at'])
        elif doc_type == 'certification' and s3_key in (user.certification_urls or []):
            certs = list(user.certification_urls)
            certs.remove(s3_key)
            user.certification_urls = certs
            user.save(update_fields=['certification_urls', 'updated_at'])

    return success
