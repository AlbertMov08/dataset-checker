Checking an open text stream

check_csv opens a path as UTF-8 with optional BOM handling. check_csv_stream
accepts text that has already been decoded, starting at its header. Open an
existing file with encoding="utf-8-sig" and newline="" to match check_csv.
A raw binary stream is not a decoded CSV source.

The command-line - input decodes bytes as strict UTF-8 regardless of the terminal locale. Invalid bytes fail before a report is published. The caller-owned input stays open.

The command-line - input removes one initial BOM, matching file decoding, including before a quoted header. Later BOM characters remain source content.

The stream function does not strip a leading BOM from decoded text. If a
StringIO contains that character, it becomes part of the first column name.
Use the file decoder to remove a file-prefix BOM. Do not strip BOM characters
from every cell: those can be intentional source content.

Both functions trim surrounding spaces from header names and preserve cell
spelling for exact duplicate detection. They leave the caller's stream open.
The stream remains at its consumed position even when validation raises an
error, so reopen or reposition it before retrying.

A runnable in-memory example:

python3 -c 'from io import StringIO; from checker import check_csv_stream; print(check_csv_stream(StringIO("item,amount\nA,2\nB,4\n"), numeric_columns=["amount"]))'

This reports two rows and an amount mean of 3.0. The standard path-based example
and the planned ML comparison are described in README.md.

Recovering after a stream validation error

The checker leaves a caller-owned stream open on failure, but does not rewind
it. A numeric selection must contain string names. Validate that selection
before opening an expensive source; malformed names fail before any reads.

For an explicit second pass that counts text rather than summarizing numbers:

python3 -c 'from io import StringIO; from checker import check_csv_stream; source = StringIO("age\nunknown\n"); print(check_csv_stream(source)); source.seek(0); print(check_csv_stream(source))'

This repeats a text-only check. In a program that catches ValueError from a
numeric pass, seek(0) before the text-only retry. A pipe or single-pass generator
cannot be rewound; reopen its source instead. Neither retry changes the source
cells or makes invalid numeric text a valid measurement.
