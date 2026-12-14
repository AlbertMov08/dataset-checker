Numeric precision

The checker converts explicitly selected numeric cells to Python floats. Equivalent spellings such as 2, 2.0, and 2e0 have the same numeric value but remain different original records for duplicate detection. Header names are trimmed; data cells are not rewritten.

A finite positive value can lose decimal digits when represented as a float. Large integers beyond exact float precision can therefore share a reported minimum or maximum. This tool is not an exact currency or accounting calculator. Numeric summaries do not change or export the source rows.

Nonfinite values and nonzero numeric inputs that become zero are rejected. Representable subnormal values are accepted. A textual zero remains zero even with a large exponent. Missing cells are omitted from numeric counts, so a column containing only missing values has null minimum, maximum, and mean.

The outlier calculation converts the parsed floats to Decimal in its own arithmetic context to keep quartile fences finite. That protects the fence arithmetic; it cannot recover digits already rounded by float conversion. The 1.5 IQR count is a review hint and does not remove rows.

Try python3 checker.py sample.csv --numeric-column age. Use the original CSV when inspecting a suspicious value and keep JSON null distinct from numeric zero. The planned ML comparison is still the next step.
