CLOSED = "closed"
class IncidentStore:
    def archive_stale(self, rec):
        self._human(rec, action="close", by="系統", at="x", to=CLOSED, reason="auto_archived")
    def archive_raw(self, rec):
        rec["status"] = CLOSED
    def archive_update(self, iid):
        self._update(iid, status="closed")
def not_a_todo(fh):
    fh.close()
