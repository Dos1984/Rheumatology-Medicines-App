# Rheumatology Medicines Safety & Education — Prototype v0.1

Clinician-facing prototype for csDMARD/bDMARD prescribing support and patient education.

## Included exemplar records
- Methotrexate (csDMARD)
- Adalimumab (bDMARD)

## Clinical governance
This prototype is not a prescribing system. Production deployment should use version-controlled, clinically reviewed data with item-level provenance. Brand/formulation-specific current SmPC information should be authoritative for licensed dosing, contraindications, warnings, adverse-effect frequencies and product instructions.

No patient-identifiable data are required or stored in this prototype.

## Evidence basis
- BSR 2025 csDMARD guideline
- BSR biologic DMARD safety guidance
- EULAR infection screening/prophylaxis guidance
- Current Irish/EU SmPC as intended product-level source of truth
- HSE/MMP/PCRS as intended Irish reimbursement/availability layer

Before clinical use, all drug records require formal pharmacy/rheumatology review and current SmPC verification.


## SmPC verification lifecycle

Clinical content is product-level and versioned. Irish medicines.ie SmPCs are preferred; EMA/UK product information may be used as an explicitly labelled fallback where an Irish SmPC is unavailable. A scheduled quarterly audit checks tracked sources (23 March, June, September and December at 06:23 UTC). A detected source change does **not** automatically overwrite prescribing data: affected clinical sections must be re-extracted and reviewed before the verified record is released. The app should display source jurisdiction, SmPC revision and last clinical verification date.

### Audit signals (not clinical verification)

The audit compares each product and source URL with the preceding successful observation in the quarterly snapshot. HTML pages may expose a labelled date; a matching date does not prove that the medical content is unchanged. For exact medicines.ie SPC viewers, the audit retrieves the linked PDF and compares its SHA-256 digest; direct PDFs are also compared by digest. A changed document URL or digest is a review signal (even metadata-only changes may alter the bytes), not proof of a prescribing revision. A first observation captures a baseline only. Unreachable sources, missing dates or ambiguous dates, and redirects require manual review; no automatic sign-off is performed. If a check fails, the next successful check starts a new baseline. A generic page-update date may differ from the actual SmPC revision date.

The two repaired audit source URLs are the current-format Irish listings for Imraldi 40 mg pen and Yuflyma 40 mg pen. The latter listing's downloadable SPC contains the 20, 40 and 80 mg syringe/pen presentations as applicable. The Imraldi listing's downloadable SPC includes the 40 mg pen. These updates are restricted to the top-level audit source URLs; embedded clinical records, linked clinical sections, previously recorded revision values and application screens remain unchanged pending clinical review. The previous quarterly snapshot is retained unchanged until the usual scheduled audit runs.

Run the isolated tests with `python -m unittest discover -s tests -p 'test_smpc_freshness_audit.py'`. The audit itself writes only the quarterly snapshot and never edits the master or application data.
