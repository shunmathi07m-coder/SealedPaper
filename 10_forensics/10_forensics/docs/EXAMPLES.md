# Reproducible examples (SIMULATED data)

`python -m scripts.make_samples` rebuilds these. The fingerprint and ledger are test doubles
(`tests/doubles.py`); the transaction hashes are placeholders that exist on no blockchain.

| Evidence | Outcome | Score | Shows |
|---|---|---|---|
| 01_registered_copy.pdf | Confirmed fingerprint match | 99.4 | Byte-identical registered copy |
| 02_pages_extracted_reordered.pdf | Confirmed fingerprint match | 94.4 | Page extraction, reordering, metadata removal |
| 03_photographed_page.jpg | Probable match | 84.2 | QR marker read from a photo, recompression |
| 04_no_fingerprint.pdf | No matching fingerprint detected | 20.0 | No attribution |

Full findings are in `samples/findings/`, reports in `samples/reports/`.
