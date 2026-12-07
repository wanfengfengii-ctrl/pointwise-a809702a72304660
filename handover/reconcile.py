from collections import defaultdict
from collections.abc import Callable

from bulletin.records import BulletinStore
from bulletin.visibility import read_handover_basis
from handover.entries import HandoverRecord, build_entry


def reconcile(store: BulletinStore, session_id: str, close_no: str,
              lookup: Callable[[dict], dict | None]) -> HandoverRecord:
    confirmed, conflicts = read_handover_basis(store, session_id)
    conflicts_by_occurrence = defaultdict(list)
    for conflict in conflicts:
        conflicts_by_occurrence[conflict.old.occurrence_id].append(conflict)
    entries = []
    for arrangement in confirmed.arrangements:
        occurrence_id = arrangement.occurrence_id
        evidence = lookup({'session_id': session_id, 'occurrence_id': occurrence_id})
        entries.append(build_entry(arrangement, evidence, tuple(conflicts_by_occurrence[occurrence_id])))
    return HandoverRecord(close_no, session_id, confirmed.edition, tuple(entries))
