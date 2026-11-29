# Account deletion

An owner can ask Quillharbor to delete a workspace. The workspace becomes read-only immediately. A grace period of 30 days runs before purge. During the grace period the owner can cancel the deletion. Export links created for the workspace stay valid for 7 days after the deletion request.

On purge day, documents, comments, API keys, and SSO settings are removed. The billing contact and invoices are retained for 90 days. Billing stops at the end of the grace period, not on the request date.

The operator tool schedules the purge. It does not delete documents itself. HARBOR-88 was requested on 20 April 2026, so grace_days is 30 and the purge date is 20 May 2026.
