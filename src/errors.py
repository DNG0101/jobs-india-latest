"""Stable public diagnostics. Exception arguments never appear in logs."""
import json
import sqlite3
from urllib.error import HTTPError, URLError


class PlatformError(ValueError):
    severity = "error"

    def __str__(self):
        return f"{self.code}: {getattr(self, 'safe_detail', self.diagnostic)}. {self.strategy}"

    @classmethod
    def issue(cls, detail):
        """Only pass internal diagnostics, known schema paths or numeric positions."""
        error=cls()
        error.safe_detail=detail
        return error


class ConfigurationError(PlatformError):
    code = "CFG_READ"
    diagnostic = "Cannot read configuration"
    strategy = "Restore a readable config.json."


class ConfigurationValidationError(PlatformError):
    code = "CFG_INVALID"
    diagnostic = "Configuration failed validation"
    strategy = "Check config.json against the supported schema."


class SourceConnectionError(PlatformError):
    code = "SOURCE_CONNECTION"
    diagnostic = "Source connection failed"
    strategy = "Wait for the next eligible source attempt."


class SourceTimeoutError(PlatformError):
    code = "SOURCE_TIMEOUT"
    diagnostic = "Source deadline elapsed"
    strategy = "Keep the checkpoint and retry on the next eligible run."


class SourceAuthenticationError(PlatformError):
    code = "SOURCE_AUTH"
    diagnostic = "Source access was denied"
    strategy = "Check source permission and the configured Actions secret."


class SourceRateLimitError(PlatformError):
    code = "SOURCE_RATE"
    diagnostic = "Source rate limit reached"
    strategy = "Respect the source allowance before the next eligible run."
    severity = "warning"


class SourceResponseError(PlatformError):
    code = "SOURCE_RESPONSE"
    diagnostic = "Source returned an unusable response"
    strategy = "Verify the configured endpoint and response contract."


class ResponseSizeLimitError(PlatformError):
    code = "SOURCE_SIZE"
    diagnostic = "Response exceeded its size limit"
    strategy = "Reduce the authorized source response size."


class JSONParsingError(PlatformError):
    code = "JSON_INVALID"
    diagnostic = "Response is incomplete or invalid JSON"
    strategy = "Keep committed records and await a complete response."


class ExtractionError(PlatformError):
    code = "EXTRACT_STRUCTURE"
    diagnostic = "Configured extraction failed"
    strategy = "Verify record paths and field mappings."


class RecordValidationError(PlatformError):
    code = "RECORD_INVALID"
    diagnostic = "Record failed validation"
    strategy = "Isolate the record and inspect required field mappings."
    severity = "warning"


class DuplicateIdentityError(PlatformError):
    code = "IDENTITY_AMBIGUOUS"
    diagnostic = "Identity could not be established safely"
    strategy = "Preserve existing identities and check stable ID mappings."
    severity = "warning"


class StateCorruptionError(PlatformError):
    code = "STATE_INVALID"
    diagnostic = "State integrity verification failed"
    strategy = "Restore the three state files from one verified revision."


class CheckpointError(PlatformError):
    code = "CHECKPOINT_FAILED"
    diagnostic = "Checkpoint could not be confirmed"
    strategy = "Verify the state branch before retrying offline."


class PersistenceError(PlatformError):
    code = "STATE_WRITE"
    diagnostic = "Could not persist local state"
    strategy = "Check disk capacity and recover the last confirmed checkpoint."


class SerialNumberError(PlatformError):
    code = "SERIAL_INVALID"
    diagnostic = "Stored serial is invalid or repeated"
    strategy = "Restore a consistent ledger before publication."


class RetentionError(PlatformError):
    code = "EXPIRY_INVALID"
    diagnostic = "Record expiry or assigned date is inconsistent"
    strategy = "Verify original timestamps and recover a consistent ledger."


class ConcurrencyError(PlatformError):
    code = "STATE_CONFLICT"
    diagnostic = "Concurrent state update detected"
    strategy = "Restart from the latest verified state branch."


class ResourceLimitError(PlatformError):
    code = "RESOURCE_LIMIT"
    diagnostic = "Resource budget exceeded"
    strategy = "Recover committed records and check configured limits."


class PublicationError(PlatformError):
    code = "PUBLISH_INVALID"
    diagnostic = "Public snapshot or deployment failed"
    strategy = "Retry publication from verified state."


class RecoveryError(PlatformError):
    code = "RECOVERY_FAILED"
    diagnostic = "Offline recovery failed"
    strategy = "Inspect the recovery summary and last verified checkpoint."


class GracefulShutdownError(PlatformError):
    code = "WORKER_STOP"
    diagnostic = "Worker stopped at a safe boundary"
    strategy = "Run offline finalization from committed state."
    severity = "warning"


def classify(exc, default):
    if isinstance(exc, PlatformError):
        return exc
    if isinstance(exc, HTTPError):
        kind = {401: SourceAuthenticationError, 403: SourceAuthenticationError,
                408: SourceTimeoutError, 429: SourceRateLimitError}.get(exc.code, SourceResponseError)
        return kind()
    if isinstance(exc, ConnectionError):
        return SourceConnectionError()
    if isinstance(exc, URLError):
        return SourceTimeoutError() if isinstance(exc.reason, TimeoutError) else SourceConnectionError()
    if isinstance(exc, json.JSONDecodeError) and default in (ExtractionError, SourceResponseError):
        return JSONParsingError()
    if isinstance(exc, sqlite3.DatabaseError):
        return StateCorruptionError()
    if isinstance(exc, MemoryError):
        return ResourceLimitError()
    if isinstance(exc, TimeoutError) and default is SourceResponseError:
        return SourceTimeoutError()
    return default()


def report(error):
    print(f"::{error.severity}::{error}", flush=True)
