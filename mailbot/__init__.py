"""Mail classification and draft-prep helper (read-only collection).

This package intentionally does not send mail. It collects new messages from the
configured accounts, normalizes them, applies rule-based classification, and
stores only minimal metadata. Bodies and drafts stay in memory or in encrypted
temporary storage at a later stage.
"""

__version__ = "0.1.0"
