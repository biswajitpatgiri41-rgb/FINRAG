class DocumentServiceError(Exception):
    """Base error for safe document service failures."""


class DocumentAccessDeniedError(DocumentServiceError):
    pass


class DocumentNotFoundError(DocumentServiceError):
    pass


class InvalidDocumentUploadError(DocumentServiceError):
    pass


class UnsupportedDocumentTypeError(DocumentServiceError):
    pass


class DocumentTooLargeError(DocumentServiceError):
    pass


class WorkspaceStorageQuotaExceededError(DocumentServiceError):
    pass


class DuplicateDocumentError(DocumentServiceError):
    pass


class IdempotencyConflictError(DocumentServiceError):
    pass


class InvalidDocumentStateError(DocumentServiceError):
    pass


class DocumentIntegrityError(DocumentServiceError):
    pass


class DocumentStorageError(DocumentServiceError):
    pass
