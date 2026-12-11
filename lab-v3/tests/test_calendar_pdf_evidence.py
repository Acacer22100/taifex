import hashlib
import pytest
from mel.free_official import pdf_calendar_rows

def test_pdf_dates_require_exact_reviewed_pdf_bytes_and_do_not_claim_pit_vintage():
    blob=b'%PDF-1.7 fixture';spec={'year':2020,'sha256':hashlib.sha256(blob).hexdigest(),'closed_weekdays':['2020-01-21','2020-01-22']}
    rows=pdf_calendar_rows(blob,spec)
    assert rows[0]['Date']=='2020-01-21' and not rows[0]['historical_publication_verified']
    with pytest.raises(ValueError):pdf_calendar_rows(blob+b' changed',spec)
    with pytest.raises(ValueError):pdf_calendar_rows(blob,dict(spec,closed_weekdays=['2020-01-25']))
