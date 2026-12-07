from dataclasses import asdict, dataclass

from bulletin.amend import receipt_matches
from bulletin.records import Amendment, Arrangement


@dataclass(frozen=True)
class HandoverEntry:
    arrangement: dict
    status: str
    receipt: dict | None
    amendment_conflicts: tuple[dict, ...]


@dataclass(frozen=True)
class HandoverRecord:
    close_no: str
    session_id: str
    edition: int
    entries: tuple[HandoverEntry, ...]

    def wire(self) -> dict:
        return asdict(self)


def build_entry(arrangement: Arrangement, evidence: dict | None, conflicts: tuple[Amendment, ...]) -> HandoverEntry:
    verified_receipt = None
    status = 'pending'
    if evidence is not None and (
        evidence.get('session_id'), evidence.get('occurrence_id')
    ) == (arrangement.session_id, arrangement.occurrence_id):
        if receipt_matches(evidence, arrangement):
            status = 'sent'
            verified_receipt = {key: evidence[key] for key in ('status', 'request_no', 'receipt_no', 'event')}
        elif evidence.get('status') == 'not_sent':
            status = 'not_sent'
    verified_conflicts = tuple(
        conflict.wire() for conflict in conflicts
        if conflict.old == arrangement and verified_receipt is not None and conflict.receipt == verified_receipt
    )
    return HandoverEntry(arrangement.wire(), status, verified_receipt, verified_conflicts)
